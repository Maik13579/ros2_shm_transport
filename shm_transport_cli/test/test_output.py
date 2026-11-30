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

"""Exercise parser errors, bounded output, field paths, and snapshot file ownership."""

import argparse
import hashlib
from pathlib import Path

import pytest
from shm_transport_cli.command import ShmTopicCommand
from shm_transport_cli.discovery import DiagnosticError, Topic
from shm_transport_cli.formatting import dump_snapshot, echo_document
from shm_transport_cli.reader import Reader
from shm_transport_interfaces.msg import ShmTransportStatus
from shm_transport_py import ShmRingBuffer
import yaml


def parse(*arguments):
    parser = argparse.ArgumentParser()
    command = ShmTopicCommand()
    command.add_arguments(parser, 'ros2 shm_topic')
    return parser.parse_args(arguments)


@pytest.fixture
def sample():
    with ShmRingBuffer() as writer:
        metadata = ShmTransportStatus()
        metadata.header.frame_id = 'map'
        metadata.message = 'm' * 128
        metadata.payload = writer.write(bytes(range(256)))
        reader = Reader()
        try:
            yield reader.receive(metadata)
        finally:
            reader.close()


def test_echo_preview_full_length_and_field_selection(sample):
    preview = echo_document(sample, parse('echo', '/data', '--truncate-length', '4'))
    assert preview['payload'] == '00 01 02 03'
    assert preview['payload_truncated']
    assert preview['payload_size_bytes'] == 256
    assert preview['metadata']['message'] == 'mmmm...'
    full = echo_document(sample, parse('echo', '/data', '--format', 'bytes', '--full-length'))
    assert full['payload'] == list(range(256))
    assert not full['payload_truncated']
    field = echo_document(sample, parse('echo', '/data', '--field', 'metadata.header.frame_id'))
    assert field == 'map'
    element = echo_document(sample, parse('echo', '/data', '--format', 'bytes',
                                          '--field', 'payload.2'))
    assert element == 2
    with pytest.raises(DiagnosticError, match='no field'):
        echo_document(sample, parse('echo', '/data', '--field', 'metadata.missing'))


def test_dump_preserves_full_metadata_payload_and_digest(sample, tmp_path):
    prefix = tmp_path / 'snapshot'
    topic = Topic('/data/_shm', 'shm_transport_interfaces/msg/ShmTransportStatus')
    result = dump_snapshot(prefix, topic, sample)
    data = Path(result['payload_file']).read_bytes()
    metadata = yaml.safe_load(Path(result['metadata_file']).read_text())
    assert data == bytes(range(256))
    assert metadata['sha256'] == hashlib.sha256(data).hexdigest()
    assert metadata['metadata']['message'] == 'm' * 128
    assert metadata['metadata']['payload']['shm_name'] == sample.descriptor.shm_name
    with pytest.raises(FileExistsError):
        dump_snapshot(prefix, topic, sample)
    assert Path(result['payload_file']).read_bytes() == data


def test_dump_rolls_back_only_its_own_files(sample, tmp_path):
    prefix = tmp_path / 'existing'
    yaml_path = tmp_path / 'existing.yaml'
    yaml_path.write_text('keep me')
    topic = Topic('/data/_shm', 'shm_transport_interfaces/msg/ShmTransportStatus')
    with pytest.raises(FileExistsError):
        dump_snapshot(prefix, topic, sample)
    assert not (tmp_path / 'existing.bin').exists()
    assert yaml_path.read_text() == 'keep me'


@pytest.mark.parametrize('arguments', [
    ['pub', '/data'], ['dump', '/data'], ['hz', '/data', '--count', '0'],
    ['check', '/data', '--timeout', '-1'], ['info', '/data', '--duration', 'nan'],
    ['bw', '/data', '--interval', 'inf'], ['echo', '/data', '--qos-depth', '0'],
])
def test_invalid_arguments_fail_without_creating_a_node(arguments):
    with pytest.raises(SystemExit) as result:
        parse(*arguments)
    assert result.value.code == 2
