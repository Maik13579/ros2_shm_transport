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

"""Command behavior built on one metadata subscription and core SHM readers."""

import sys

from shm_transport_cli.discovery import discover_topics, endpoint_description, qos_description
from shm_transport_cli.formatting import dump_snapshot, echo_document, emit
from shm_transport_cli.runtime import Session


def rejection(sample):
    if sample.error:
        print(f'Rejected snapshot: {sample.error}', file=sys.stderr, flush=True)


def run_list(args):
    with Session() as session:
        session.spin(args.discovery_time)
        for topic in discover_topics(session.node):
            line = topic.name
            if args.show_types:
                line += f' [{topic.type_name}]'
            if topic.error:
                line += ' [unverified: interface unavailable]'
            print(line)
    return 0


def run_info(args):
    with Session() as session:
        session.resolve(args)
        reason = session.run(args, 'inspect')
        report = {'metadata_topic': session.topic.name, 'message_type': session.topic.type_name,
                  'selected_qos': qos_description(session.qos),
                  'publishers': [endpoint_description(p) for p in session.publishers],
                  'subscribers': [endpoint_description(p) for p in
                                  session.node.get_subscriptions_info_by_topic(
                                      session.topic.name)],
                  'snapshot_validated': False, 'stop_reason': reason,
                  'allocations': list(session.reader.measurements.allocations.values())}
        emit(report)
        return status(reason, any('allocation' in item for item in report['allocations']))


def status(reason, usable):
    if reason == 'interrupted':
        return 130
    if reason == 'timeout':
        print('Timed out waiting for a usable observation.', file=sys.stderr)
        return 1
    if not usable:
        print('No usable observations received.', file=sys.stderr)
        return 1
    return 0


def run_echo(args):
    with Session() as session:
        session.resolve(args)
        emitted = 0

        def receive(sample):
            nonlocal emitted
            rejection(sample)
            if sample.usable:
                emit(echo_document(sample, args))
                emitted += 1

        reason = session.run(args, 'metadata' if args.metadata_only else 'read',
                             on_sample=receive, once=args.once)
        return status(reason, emitted > 0)


def run_monitor(args):
    mode = 'read' if args.verb != 'hz' or args.validate else 'metadata'
    with Session() as session:
        session.resolve(args)

        def report(reason='observing'):
            emit({'metadata_topic': session.topic.name, 'message_type': session.topic.type_name,
                  'stop_reason': reason, **session.reader.measurements.report()})

        reason = session.run(args, mode, on_tick=report if args.verb != 'check' else None)
        report(reason)
        measurements = session.reader.measurements
        usable = measurements.valid_count if mode == 'read' else measurements.metadata_count
        result = status(reason, usable > 0)
        if args.verb == 'check' and measurements.rejected_count:
            return 1 if result == 0 else result
        return result


def run_dump(args):
    with Session() as session:
        session.resolve(args)
        saved = None

        def receive(sample):
            nonlocal saved
            rejection(sample)
            if sample.usable:
                saved = dump_snapshot(args.output, session.topic, sample)
                emit(saved)

        reason = session.run(args, 'read', on_sample=receive, once=True)
        return status(reason, saved is not None)
