"""
Watches a running ROS 2 system for one window. Needs ROS, as does the probe it uses.

It only reads the graph, listens, and asks each node for its parameters, which also shows whether
it answers. It publishes nothing and offers no services.
"""
import time
from collections import Counter

import rclpy
from rcl_interfaces.srv import DescribeParameters, GetParameters, ListParameters
from rclpy.context import Context
from rclpy.node import Node, NodeNameNonExistentError
from rclpy.parameter import Parameter, parameter_value_to_python
from rclpy.qos import QoSCompatibility, qos_check_compatible
from rclpy.signals import SignalHandlerOptions

from fault_diagnosis.probe import FETCH_S, Probe
from fault_diagnosis.recording import SCHEMA_VERSION

# A fixed name, so that a recorder that was killed a moment ago is removed too.
NODE_NAME = 'fault_diagnosis_recorder'
OWN_NODES = {f'/{NODE_NAME}'}

COMPATIBILITY = {
    QoSCompatibility.OK: 'ok',
    QoSCompatibility.WARNING: 'warning',
    QoSCompatibility.ERROR: 'error',
}

# What rmw calls an endpoint's node before it has discovered that node.
UNKNOWN_NODE = '_NODE_NAME_UNKNOWN_'

QUIET_S = 2.0
MIN_DISCOVERY_S = 3.0
MAX_DISCOVERY_S = 10.0
POLL_S = 0.1

# Listen a little before and after the window. A new subscription needs a moment to connect, and
# the messages on either side show whether any were missed at its edges.
MARGIN_S = 1.0

# How long a node may take to answer all of the calls. A healthy one needs a few milliseconds.
ANSWER_S = 2.0
LIST_SERVICE = 'list_parameters'

# The remapping in `_create_node` also applies to subscriptions.
UNAVAILABLE = {'/parameter_events': 'this tool cannot listen to it'}


def record(window_s, intended_types, on_window_open):
    """
    Wait for discovery to settle, observe for `window_s` seconds and return the recording.

    `intended_types` maps topics to listen to, even if they aren't in the graph, to their types.
    `on_window_open` is called once, when anything that appears from then on counts as a change.
    """
    context = Context()
    # Leave Ctrl+C to Python.
    rclpy.init(context=context, signal_handler_options=SignalHandlerOptions.NO)
    try:
        node = _create_node(context)
        try:
            discovery = _discover(node)
            probe = Probe(node, UNAVAILABLE, intended_types)
            probe.follow(_graph(node)[0]['endpoints'])
            probe.listen(time.monotonic() + MARGIN_S)
            window_start_ns = time.time_ns()
            graph, qos_pairs, changes = _observe(node, probe, window_s, on_window_open)
            probe.listen(time.monotonic() + MARGIN_S)
            responding, parameters = _ask(node, graph['nodes'])
        finally:
            node.destroy_node()
    finally:
        rclpy.shutdown(context=context)
    return {
        'schema_version': SCHEMA_VERSION,
        'started_at': time.strftime(
            '%Y-%m-%dT%H:%M:%SZ', time.gmtime(window_start_ns // 10**9)),
        'window_start_ns': window_start_ns,
        'window_s': window_s,
        'discovery': discovery,
        **graph,
        'responding': responding,
        'parameters': parameters,
        'qos_pairs': qos_pairs,
        'topics': probe.topics,
        'probe_stopped': _stop(probe.stopped, window_start_ns),
        'changes': changes,
    }


def _stop(stopped, window_start_ns):
    if not stopped:
        return None
    stopped_ns, reason = stopped
    return {'t_s': round((stopped_ns - window_start_ns) / 1e9, 3), 'reason': reason}


def _create_node(context):
    return Node(
        NODE_NAME,
        context=context,
        use_global_arguments=False,
        enable_rosout=False,
        start_parameter_services=False,
        parameter_overrides=[Parameter('start_type_description_service', value=False)],
        # Every rclpy node announces its parameters on /parameter_events, and this can't be
        # turned off. Move it to a private topic, so the target never hears it.
        cli_args=['--ros-args', '-r', f'/parameter_events:=/{NODE_NAME}/parameter_events'])


def _discover(node):
    start = last_change = time.monotonic()
    graph, _ = _graph(node)
    while True:
        time.sleep(POLL_S)
        latest, _ = _graph(node)
        now = time.monotonic()
        if latest != graph:
            graph, last_change = latest, now
        settled = now - last_change >= QUIET_S
        if (settled and now - start >= MIN_DISCOVERY_S) or now - start >= MAX_DISCOVERY_S:
            return {'duration_s': round(now - start, 3), 'settled': settled}


def _observe(node, probe, window_s, on_window_open):
    """Return the graph and QoS pairs at the end of the window, and the changes during it."""
    start = time.monotonic()
    graph, profiles = _graph(node)
    on_window_open()
    changes = []
    end = start + window_s
    while (now := time.monotonic()) < end:
        probe.listen(min(now + POLL_S, end))
        latest, profiles = _graph(node)
        probe.follow(latest['endpoints'])
        changes += _changes(graph, latest, round(time.monotonic() - start, 3))
        graph = latest
    return graph, _qos_pairs(graph['endpoints'], profiles), changes


def _ask(node, names):
    """
    Return whether each node answers a parameter call, or None if it couldn't be asked, and the
    parameters of each, or None if they didn't come in time.

    All are asked at the same time, so that several hung nodes take no longer than one.
    """
    # Two nodes with the same name share one service, so an answer could come from either.
    questions = {
        name: _Questions(node, name) for name, count in Counter(names).items()
        if count == 1 and _has_parameter_services(node, name)}
    end = time.monotonic() + ANSWER_S
    while time.monotonic() < end and any(q.parameters is None for q in questions.values()):
        for asked in questions.values():
            asked.proceed()
        time.sleep(FETCH_S)
    return (
        {name: questions[name].answered if name in questions else None for name in names},
        {name: questions[name].parameters if name in questions else None for name in names})


class _Questions:
    """Asks one node for its parameters: first their names, then their values and descriptions."""

    def __init__(self, node, name):
        self.answered = None
        self.parameters = None
        self._list, self._get, self._describe = (
            node.create_client(type_, f'{name}/{service}') for type_, service in (
                (ListParameters, LIST_SERVICE), (GetParameters, 'get_parameters'),
                (DescribeParameters, 'describe_parameters')))
        self._waiting = [(self._list, ListParameters.Request())]
        self._asked = []
        self._answers = {}

    def proceed(self):
        """Ask what can be asked by now, and take the answers that have come."""
        if self.parameters is not None:
            return
        for client, request in list(self._waiting):
            if client.service_is_ready():
                client.call_async(request)
                self._waiting.remove((client, request))
                self._asked.append(client)
                self.answered = bool(self.answered)
        for client in list(self._asked):
            # Without an executor, which would also take the messages meant for the probe.
            with client.handle:
                header, answer = client.handle.take_response(client.srv_type.Response)
            if header is not None:
                self._asked.remove(client)
                self._answers[client] = answer
                self.answered = True
                if client is self._list:
                    self._ask_about(answer.result.names)
        if not self._waiting and not self._asked and self._list in self._answers:
            self.parameters = self._combined()

    def _ask_about(self, names):
        if names:
            self._waiting += [(self._get, GetParameters.Request(names=names)),
                              (self._describe, DescribeParameters.Request(names=names))]

    def _combined(self):
        names = self._answers[self._list].result.names
        if not names:
            return {}
        values = self._answers[self._get].values
        descriptors = self._answers[self._describe].descriptors
        # A node leaves everything out if it can't give one of them.
        values = values if len(values) == len(names) else [None] * len(names)
        descriptors = descriptors if len(descriptors) == len(names) else [None] * len(names)
        return {
            name: {'value': value and _plain(parameter_value_to_python(value)),
                   'description': descriptor.description if descriptor else ''}
            for name, value, descriptor in zip(names, values, descriptors)}


def _plain(value):
    """Return a parameter's value in a form that JSON can hold."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    return [item[0] if isinstance(item, bytes) else item for item in value]


def _has_parameter_services(node, name):
    namespace, _, base = name.rpartition('/')
    try:
        services = node.get_service_names_and_types_by_node(base, namespace or '/')
    except NodeNameNonExistentError:
        return False
    return f'{name}/{LIST_SERVICE}' in dict(services)


def _changes(old, new, t_s):
    # Two nodes can share a name, so count them.
    old_nodes, new_nodes = Counter(old['nodes']), Counter(new['nodes'])
    changes = [{'change': 'disappeared', 'node': n} for n in (old_nodes - new_nodes).elements()]
    changes += [{'change': 'appeared', 'node': n} for n in (new_nodes - old_nodes).elements()]
    changes += [{'change': 'disappeared', 'endpoint': e}
                for e in old['endpoints'] if e not in new['endpoints']]
    changes += [{'change': 'appeared', 'endpoint': e}
                for e in new['endpoints'] if e not in old['endpoints']]
    return [{'t_s': t_s, **change} for change in changes]


def _qos_pairs(endpoints, profiles):
    """Return ROS's own verdict on every publisher and subscriber that share a topic."""
    subscribers = {}
    for e in endpoints:
        if e['kind'] == 'subscriber':
            subscribers.setdefault(e['topic'], []).append(e['gid'])
    pairs = []
    for e in endpoints:
        if e['kind'] != 'publisher':
            continue
        for subscriber in subscribers.get(e['topic'], []):
            compatibility, reason = qos_check_compatible(
                profiles[e['gid']], profiles[subscriber])
            pairs.append({
                'topic': e['topic'],
                'publisher': e['gid'],
                'subscriber': subscriber,
                'compatibility': COMPATIBILITY[compatibility],
                'reason': reason,
            })
    return pairs


def _graph(node):
    """Return the graph as it is recorded, and each endpoint's QoS profile by gid."""
    nodes = [_full_name(name, namespace)
             for name, namespace in node.get_node_names_and_namespaces()]
    found = [
        (_endpoint(kind, topic, info), info.qos_profile)
        for topic, _ in node.get_topic_names_and_types()
        for kind, infos in (
            ('publisher', node.get_publishers_info_by_topic(topic)),
            ('subscriber', node.get_subscriptions_info_by_topic(topic)))
        for info in infos]
    graph = {
        'nodes': sorted(n for n in nodes if n not in OWN_NODES),
        'endpoints': sorted((e for e, _ in found if e['node'] not in OWN_NODES),
                            key=lambda e: (e['topic'], e['kind'], e['gid'])),
    }
    return graph, {e['gid']: profile for e, profile in found}


def _endpoint(kind, topic, info):
    qos = info.qos_profile
    unknown = info.node_name == UNKNOWN_NODE
    return {
        'kind': kind,
        'node': None if unknown else _full_name(info.node_name, info.node_namespace),
        'topic': topic,
        'type': info.topic_type,
        'gid': bytes(info.endpoint_gid).hex(),
        'qos': {
            'reliability': qos.reliability.name.lower(),
            'durability': qos.durability.name.lower(),
            'history': qos.history.name.lower(),
            'depth': qos.depth,
            'deadline_ns': qos.deadline.nanoseconds,
            'lifespan_ns': qos.lifespan.nanoseconds,
            'liveliness': qos.liveliness.name.lower(),
            'liveliness_lease_ns': qos.liveliness_lease_duration.nanoseconds,
        },
    }


def _full_name(name, namespace):
    return f'{namespace.rstrip("/")}/{name}'
