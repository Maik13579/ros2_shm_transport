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

"""The ros2 shm_topic command and its diagnostic subcommands."""

import argparse
import math
import sys

from ros2cli.command import CommandExtension

from shm_transport_cli import operations
from shm_transport_cli.completion import ShmTopicNameCompleter


def positive_seconds(value):
    number = float(value)
    if not math.isfinite(number) or number <= 0:
        raise argparse.ArgumentTypeError('must be a finite positive number')
    return number


def positive_int(value):
    number = int(value)
    if number <= 0:
        raise argparse.ArgumentTypeError('must be a positive integer')
    return number


def add_observation_arguments(parser):
    topic = parser.add_argument('topic', help='Base topic or actual metadata topic')
    topic.completer = ShmTopicNameCompleter()
    parser.add_argument('--type', help='Explicit metadata message type')
    parser.add_argument('--timeout', type=positive_seconds, default=5.0,
                        help='Discovery/usable-observation idle timeout in seconds (default: 5)')
    parser.add_argument('--duration', type=positive_seconds,
                        help='Observation duration from the first metadata message, in seconds')
    parser.add_argument('--count', type=positive_int,
                        help='Stop after this many metadata messages, including rejected reads')
    parser.add_argument('--qos-reliability', choices=['auto', 'reliable', 'best_effort'],
                        default='auto')
    parser.add_argument('--qos-durability', choices=['auto', 'transient_local', 'volatile'],
                        default='auto')
    parser.add_argument('--qos-depth', type=positive_int, default=10)
    parser.set_defaults(interval=1.0)


class ShmTopicCommand(CommandExtension):
    """Discover, inspect, and diagnose shared-memory topics."""

    def add_arguments(self, parser, cli_name, *, argv=None):
        self.parser = parser
        verbs = parser.add_subparsers(dest='verb', metavar='COMMAND')
        listing = verbs.add_parser(
            'list', help='List SHM metadata topics, including hidden topics')
        listing.add_argument('-t', '--show-types', action='store_true')
        listing.add_argument('--discovery-time', type=positive_seconds, default=1.0)
        listing.set_defaults(operation=operations.run_list)
        descriptions = {
            'info': ('Show endpoints and allocation headers', operations.run_info),
            'echo': ('Print metadata and payload previews', operations.run_echo),
            'hz': ('Measure metadata and validated snapshot rates', operations.run_monitor),
            'bw': ('Measure successfully copied payload throughput', operations.run_monitor),
            'check': ('Validate snapshots and report rejections', operations.run_monitor),
            'dump': ('Save one metadata and binary payload pair', operations.run_dump),
        }
        for name, (help_text, operation) in descriptions.items():
            subparser = verbs.add_parser(name, help=help_text)
            add_observation_arguments(subparser)
            subparser.set_defaults(operation=operation)
            if name == 'info':
                subparser.set_defaults(duration=1.0)
            if name == 'echo':
                subparser.add_argument('--once', action='store_true')
                subparser.add_argument('--metadata-only', action='store_true')
                subparser.add_argument(
                    '--field', help='Dotted output path, e.g. metadata.shm_name')
                subparser.add_argument('--format', choices=['hex', 'bytes'], default='hex')
                subparser.add_argument('--truncate-length', type=positive_int, default=64)
                subparser.add_argument('--full-length', action='store_true')
            if name in ('hz', 'bw'):
                subparser.add_argument('--interval', type=positive_seconds, default=1.0)
            if name == 'hz':
                subparser.add_argument('--validate', action='store_true')
            if name == 'check':
                subparser.set_defaults(duration=5.0)
            if name == 'dump':
                subparser.add_argument('--output', required=True, help='Output file prefix')

    def main(self, *, parser, args):
        if not hasattr(args, 'operation'):
            self.parser.print_help()
            return 0
        try:
            return args.operation(args)
        except KeyboardInterrupt:
            return 130
        except BrokenPipeError:
            return 0
        except Exception as error:
            print(f'Error: {error}', file=sys.stderr)
            return 1
