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

"""Bounded YAML views and paired snapshot exports."""

from collections.abc import Mapping
import hashlib
from pathlib import Path

from rosidl_runtime_py.convert import message_to_ordereddict
from shm_transport_cli.discovery import DiagnosticError
import yaml


def plain(value):
    if isinstance(value, Mapping):
        return {key: plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(item) for item in value]
    return value


def bounded(value, limit):
    if isinstance(value, dict):
        return {key: bounded(item, limit) for key, item in value.items()}
    if isinstance(value, list):
        return ([bounded(item, limit) for item in value[:limit]] +
                (['...'] if len(value) > limit else []))
    if isinstance(value, str) and len(value) > limit:
        return value[:limit] + '...'
    return value


def echo_document(sample, args):
    result = {'metadata': plain(message_to_ordereddict(sample.metadata))}
    if not args.full_length:
        result = bounded(result, args.truncate_length)
    if sample.data is not None:
        preview = sample.data if args.full_length else sample.data[:args.truncate_length]
        result.update(payload=preview.hex(' ') if args.format == 'hex' else list(preview),
                      payload_size_bytes=len(sample.data), payload_format=args.format,
                      payload_truncated=len(preview) != len(sample.data))
    if args.field:
        try:
            for field in args.field.split('.'):
                result = result[int(field)] if isinstance(result, list) else result[field]
        except (KeyError, IndexError, TypeError, ValueError) as error:
            raise DiagnosticError(f"Output has no field '{args.field}'") from error
    return result


def emit(document):
    print(yaml.safe_dump(plain(document), sort_keys=False, explicit_start=True),
          end='', flush=True)


def dump_snapshot(prefix, topic, sample):
    """Create a metadata/binary pair exclusively, removing only files created here on failure."""
    binary = Path(str(prefix) + '.bin')
    metadata = Path(str(prefix) + '.yaml')
    document = {'metadata_topic': topic.name, 'message_type': topic.type_name,
                'metadata': plain(message_to_ordereddict(sample.metadata)),
                'payload_file': binary.name, 'payload_size_bytes': len(sample.data),
                'sha256': hashlib.sha256(sample.data).hexdigest()}
    created = []
    try:
        with binary.open('xb') as output:
            created.append(binary)
            output.write(sample.data)
        with metadata.open('x', encoding='utf-8') as output:
            created.append(metadata)
            yaml.safe_dump(document, output, sort_keys=False)
    except BaseException:
        for path in reversed(created):
            path.unlink()
        raise
    return {'metadata_file': str(metadata), 'payload_file': str(binary),
            'payload_size_bytes': len(sample.data), 'sha256': document['sha256']}
