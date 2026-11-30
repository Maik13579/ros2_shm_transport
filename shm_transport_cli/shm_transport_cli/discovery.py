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

"""Discover descriptor-bearing ROS types and compatible metadata QoS."""

from dataclasses import dataclass

from rclpy.expand_topic_name import expand_topic_name
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy
from rclpy.validate_full_topic_name import validate_full_topic_name
from rosidl_runtime_py.utilities import get_message
from shm_transport_interfaces.msg import ShmPayload
from shm_transport_py import make_metadata_qos, resolve_metadata_topic


class DiagnosticError(RuntimeError):
    """A user-actionable discovery or diagnostic failure."""


@dataclass(frozen=True)
class Topic:
    name: str
    type_name: str
    message_class: object = None
    error: str = ''


def load_type(type_name):
    try:
        return get_message(type_name)
    except (ImportError, AttributeError, ValueError) as error:
        raise DiagnosticError(
            f"Cannot load metadata interface '{type_name}'. Install and source its "
            f'interface package. Details: {error}') from error


def supported_type(message_class):
    if message_class is ShmPayload:
        return True
    fields = message_class.get_fields_and_field_types()
    return (fields.get('payload', '').replace('/msg/', '/') ==
            'shm_transport_interfaces/ShmPayload')


def discover_topics(node):
    """Include hidden topics; mark unloadable /_shm candidates as unverified."""
    result = []
    for name, types in node.get_topic_names_and_types():
        for type_name in types:
            try:
                cls = load_type(type_name)
            except DiagnosticError as error:
                if name.endswith('/_shm'):
                    result.append(Topic(name, type_name, error=str(error)))
                continue
            if supported_type(cls):
                result.append(Topic(name, type_name, cls))
    return sorted(result, key=lambda topic: (topic.name, topic.type_name))


def select_topic(node, name, type_name=None):
    """Resolve a base name first, then an exact remapped metadata name."""
    expanded = expand_topic_name(name.rstrip('/'), node.get_name(), node.get_namespace())
    validate_full_topic_name(expanded)
    candidates = list(dict.fromkeys([resolve_metadata_topic(expanded), expanded]))
    graph = dict(node.get_topic_names_and_types())
    explicit_class = load_type(type_name) if type_name else None
    if explicit_class is not None and not supported_type(explicit_class):
        raise DiagnosticError(f"'{type_name}' does not contain a ShmPayload descriptor")
    for candidate in candidates:
        types = graph.get(candidate, [])
        if type_name:
            if type_name in types:
                return Topic(candidate, type_name, explicit_class)
            continue
        supported = []
        missing = []
        for discovered_type in types:
            try:
                cls = load_type(discovered_type)
            except DiagnosticError as error:
                missing.append(error)
                continue
            if supported_type(cls):
                supported.append(Topic(candidate, discovered_type, cls))
        if len(supported) > 1:
            raise DiagnosticError(f"Multiple SHM types on '{candidate}'; select one with --type")
        if supported:
            return supported[0]
        if missing:
            raise missing[0]
    return None


def choose_qos(publishers, args):
    """Prefer reliable/retained delivery when compatible with every visible writer."""
    reliable = bool(publishers) and all(
        p.qos_profile.reliability == ReliabilityPolicy.RELIABLE for p in publishers)
    transient = bool(publishers) and all(
        p.qos_profile.durability == DurabilityPolicy.TRANSIENT_LOCAL for p in publishers)
    if args.qos_reliability != 'auto':
        reliable = args.qos_reliability == 'reliable'
    if args.qos_durability != 'auto':
        transient = args.qos_durability == 'transient_local'
    return make_metadata_qos(reliable, transient, args.qos_depth)


def qos_description(qos):
    return {'reliability': qos.reliability.name.lower(),
            'durability': qos.durability.name.lower(),
            'history': qos.history.name.lower(), 'depth': qos.depth}


def endpoint_description(endpoint):
    return {'node_name': endpoint.node_name, 'node_namespace': endpoint.node_namespace,
            'type': endpoint.topic_type,
            'gid': bytes(endpoint.endpoint_gid).hex(),
            'qos': qos_description(endpoint.qos_profile)}
