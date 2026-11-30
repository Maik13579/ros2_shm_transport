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

"""Discover metadata by schema and negotiate QoS without application adapters."""

from types import SimpleNamespace

import pytest
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy
from shm_transport_cli.discovery import (choose_qos, DiagnosticError, discover_topics,
                                         load_type, select_topic, supported_type)
from shm_transport_interfaces.msg import ShmPayload, ShmTransportStatus
from shm_transport_py import make_metadata_qos


class Graph:
    def __init__(self, topics):
        self.topics = topics

    def get_topic_names_and_types(self):
        return self.topics

    def get_name(self):
        return 'probe'

    def get_namespace(self):
        return '/robot'


def test_discovery_checks_types_and_includes_hidden_and_remapped_topics():
    graph = Graph([
        ('/robot/map/_shm', ['shm_transport_interfaces/msg/ShmPayload']),
        ('/robot/remapped', ['shm_transport_interfaces/msg/ShmTransportStatus']),
        ('/robot/fake/_shm', ['std_msgs/msg/String']),
        ('/robot/unknown/_shm', ['missing_interface_package/msg/Foo']),
        ('/robot/ordinary', ['std_msgs/msg/String']),
    ])
    result = discover_topics(graph)
    assert [topic.name for topic in result] == [
        '/robot/map/_shm', '/robot/remapped', '/robot/unknown/_shm']
    assert result[0].message_class is ShmPayload
    assert result[1].message_class is ShmTransportStatus
    assert result[2].message_class is None
    assert 'interface package' in result[2].error


def test_select_prefers_metadata_and_accepts_exact_remapped_names():
    graph = Graph([
        ('/robot/map', ['std_msgs/msg/String']),
        ('/robot/map/_shm', ['shm_transport_interfaces/msg/ShmPayload']),
        ('/robot/remapped', ['shm_transport_interfaces/msg/ShmTransportStatus']),
    ])
    assert select_topic(graph, 'map').name == '/robot/map/_shm'
    assert select_topic(graph, '/robot/map/_shm').message_class is ShmPayload
    assert select_topic(graph, 'remapped').message_class is ShmTransportStatus
    assert select_topic(graph, 'absent') is None


def test_ambiguous_type_needs_explicit_selection():
    graph = Graph([('/robot/data/_shm', [
        'shm_transport_interfaces/msg/ShmPayload',
        'shm_transport_interfaces/msg/ShmTransportStatus'])])
    with pytest.raises(DiagnosticError, match='--type'):
        select_topic(graph, 'data')
    selected = select_topic(graph, 'data', 'shm_transport_interfaces/msg/ShmPayload')
    assert selected.message_class is ShmPayload
    with pytest.raises(DiagnosticError, match='does not contain'):
        select_topic(graph, 'data', 'std_msgs/msg/String')


def test_missing_interface_is_actionable_and_generic_schema_is_supported():
    assert supported_type(ShmPayload)
    assert supported_type(ShmTransportStatus)
    assert not supported_type(load_type('std_msgs/msg/String'))
    with pytest.raises(DiagnosticError, match='Install and source'):
        load_type('not_installed_interfaces/msg/Metadata')


@pytest.mark.parametrize('profiles,reliable,transient', [
    ([], False, False),
    ([(True, True)], True, True),
    ([(False, False)], False, False),
    ([(True, True), (False, False)], False, False),
    ([(True, True), (True, False)], True, False),
    ([(True, True), (False, True)], False, True),
])
def test_automatic_qos_matches_all_known_publishers(profiles, reliable, transient):
    args = SimpleNamespace(qos_reliability='auto', qos_durability='auto', qos_depth=10)
    endpoints = [SimpleNamespace(qos_profile=make_metadata_qos(*profile)) for profile in profiles]
    qos = choose_qos(endpoints, args)
    assert (qos.reliability == ReliabilityPolicy.RELIABLE) == reliable
    assert (qos.durability == DurabilityPolicy.TRANSIENT_LOCAL) == transient
    assert qos.depth == 10


def test_explicit_qos_overrides_automatic_policy():
    args = SimpleNamespace(qos_reliability='best_effort',
                           qos_durability='volatile', qos_depth=2)
    endpoint = SimpleNamespace(qos_profile=make_metadata_qos(True, True))
    qos = choose_qos([endpoint], args)
    assert qos.reliability == ReliabilityPolicy.BEST_EFFORT
    assert qos.durability == DurabilityPolicy.VOLATILE
    assert qos.depth == 2
