# Copyright 2026 Maik Knof
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""ROS node lifecycle, discovery deadlines, and observation loops."""

import os
import sys
import time

import rclpy
from rclpy.context import Context
from rclpy.executors import SingleThreadedExecutor
from rclpy.node import Node

from shm_transport_cli.discovery import choose_qos, DiagnosticError, select_topic
from shm_transport_cli.reader import Reader


class Session:
    """Own a CLI node and release every subscription and mapping on exit."""

    def __init__(self):
        self.context = None
        self.node = None
        self.executor = None
        self.reader = None
        self.subscription = None
        self.topic = None
        self.publishers = []
        self.qos = None

    def __enter__(self):
        self.context = Context()
        try:
            rclpy.init(args=[], context=self.context)
            self.node = Node(f'_shm_topic_cli_{os.getpid()}', context=self.context,
                             start_parameter_services=False)
            self.executor = SingleThreadedExecutor(context=self.context)
            self.executor.add_node(self.node)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, *_):
        if self.subscription is not None:
            self.node.destroy_subscription(self.subscription)
        if self.reader is not None:
            self.reader.close()
        if self.executor is not None:
            self.executor.shutdown()
        if self.node is not None:
            self.node.destroy_node()
        if self.context is not None and self.context.ok():
            self.context.shutdown()

    def spin(self, duration):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            self.executor.spin_once(timeout_sec=min(0.05, max(0, deadline - time.monotonic())))

    def resolve(self, args):
        deadline = time.monotonic() + args.timeout
        while True:
            topic = select_topic(self.node, args.topic, args.type)
            if topic is not None:
                publishers = [p for p in self.node.get_publishers_info_by_topic(topic.name)
                              if p.topic_type == topic.type_name]
                if publishers:
                    self.topic, self.publishers = topic, publishers
                    self.qos = choose_qos(publishers, args)
                    if args.qos_durability == 'auto' and len({
                            p.qos_profile.durability for p in publishers}) > 1:
                        print('Mixed publisher durability: auto QoS uses volatile delivery; '
                              'retained snapshots are not requested.', file=sys.stderr)
                    return
            if time.monotonic() >= deadline:
                raise DiagnosticError(f"No SHM publisher discovered for '{args.topic}' "
                                      f'within {args.timeout:g} seconds')
            self.executor.spin_once(timeout_sec=0.05)

    def run(self, args, mode, on_sample=None, on_tick=None, once=False):
        self.reader = Reader(mode)
        last_usable = time.monotonic()
        last_report = last_usable
        complete = False

        def receive(metadata):
            nonlocal last_usable, complete
            sample = self.reader.receive(metadata)
            if sample.usable:
                last_usable = sample.arrived
            if on_sample is not None:
                on_sample(sample)
            complete = once and sample.usable

        self.subscription = self.node.create_subscription(
            self.topic.message_class, self.topic.name, receive, self.qos)
        try:
            while True:
                self.executor.spin_once(timeout_sec=0.05)
                now = time.monotonic()
                measurements = self.reader.measurements
                if complete:
                    return 'once'
                if args.count is not None and measurements.metadata_count >= args.count:
                    return 'count'
                if (args.duration is not None and measurements.first is not None and
                        now - measurements.first >= args.duration):
                    return 'duration'
                if now - last_usable >= args.timeout:
                    return 'timeout'
                if (on_tick is not None and measurements.metadata_count and
                        now - last_report >= args.interval):
                    on_tick()
                    last_report = now
        except KeyboardInterrupt:
            return 'interrupted'
