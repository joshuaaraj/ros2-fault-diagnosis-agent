"""
What an LLM can look up in a recording. A result holds measurements, never a verdict or a hint.
"""
import json
from statistics import median

from fault_diagnosis.blind_spots import seen_endpoints, why_unheard
from fault_diagnosis.checks import frame_owners, hearing_problem, listed_nodes
from fault_diagnosis.dataflow import CLOCK_TOPIC, ROS_TOPICS, TF_TOPICS, find_links, frame_topic
from fault_diagnosis.frames import (
    heard_frames, measure_age, received_parents, stamp_ages_s, update_intervals_s)
from fault_diagnosis.names import UnknownName
from fault_diagnosis.rates import longest_silence, measure_rates, unseen
from fault_diagnosis.simulated_time import why_age_unknown

# About 1,000 tokens.
MAX_CHARS = 3000

# Durations that mean "no limit", in nanoseconds.
NO_LIMIT = (0, 2**63 - 1)


def _tool(name, description, argument=None, meaning=None):
    return {
        'name': name,
        'description': description,
        'parameters': {
            'type': 'object',
            'properties': {argument: {'type': 'string', 'description': meaning}}
            if argument else {},
            'required': [argument] if argument else [],
        },
    }


TOOLS = [
    _tool('list_nodes',
          'List every live node, whether the manifest lists it if there is one, and any node that '
          'joined or left during the recording.'),
    _tool('get_node',
          'Get the topics that a node publishes and subscribes to, except /rosout and '
          '/parameter_events, which every node has, and whether it answered a parameter call '
          '(null if it could not be asked).',
          'node', 'Full name of the node'),
    _tool('get_topic',
          "Get a topic's type, its publishers and subscribers with their QoS, the rate at which "
          'it was sent, the longest gap between messages, and how old header stamps were when '
          'sent.',
          'topic', 'Full name of the topic'),
    _tool('get_frame',
          "Get a TF frame's parent, the nodes that publish on its topic, the age of its "
          'transforms and the interval between updates.',
          'child', 'Name of the child frame'),
]


class LookupFailed(Exception):
    """A call that can't be answered. The message is shown to the LLM."""


class Lookups:
    def __init__(self, recording, manifest, names):
        self._recording = recording
        self._manifest = manifest
        self._names = names
        self._rates = measure_rates(recording)

    def call(self, name, arguments):
        """Return the result of a tool call and a one-line summary of it, or raise LookupFailed."""
        (tool,) = (tool for tool in TOOLS if tool['name'] == name)
        wanted = tool['parameters']['required']
        if set(arguments) != set(wanted):
            raise LookupFailed(f'{name} takes ' + (
                f'exactly one argument, {wanted[0]}' if wanted else 'no arguments'))
        try:
            result, summary = getattr(self, f'_{name}')(*arguments.values())
        except UnknownName as error:
            raise LookupFailed(str(error)) from error
        return _trim(result), summary

    def _list_nodes(self):
        nodes, listed = self._recording['nodes'], listed_nodes(self._manifest)
        changes = {
            key: [{'node': c['node'], 'at_s': c['t_s']} for c in self._recording['changes']
                  if 'node' in c and c['change'] == change]
            for key, change in (('joined', 'appeared'), ('left', 'disappeared'))}
        given = self._manifest['given']
        unlisted = sum(node not in listed for node in nodes)
        return (
            {'nodes': [{'node': node, **({'in_manifest': node in listed} if given else {})}
                       for node in nodes],
             **changes},
            f'live nodes: {len(nodes)}, '
            + (f'not in the manifest: {unlisted}, ' if given else '') +
            f'joined: {len(changes["joined"])}, left: {len(changes["left"])}')

    def _get_node(self, name):
        node = self._names.find('node', name)
        topics = {
            kind: sorted({e['topic'] for e in self._recording['endpoints']
                          if (e['kind'], e['node']) == (kind, node)
                          and e['topic'] not in ROS_TOPICS})
            for kind in ('publisher', 'subscriber')}
        live = node in self._recording['nodes']
        return (
            {'node': node, 'in_graph': live,
             'answered_parameter_call': self._recording['responding'].get(node),
             'publishes': topics['publisher'], 'subscribes_to': topics['subscriber']},
            f'{node}: {"in" if live else "not in"} the graph, '
            f'publishes: {len(topics["publisher"])}, subscribes to: {len(topics["subscriber"])}')

    def _get_topic(self, name):
        topic = self._names.find('topic', name)
        rate = self._rates.get(topic) or unseen(topic, self._recording)
        endpoints = [e for e in self._recording['endpoints'] if e['topic'] == topic]
        types = sorted({e['type'] for e in endpoints})
        users = {kind: [_user(e, with_type=len(types) > 1)
                        for e in endpoints if e['kind'] == kind]
                 for kind in ('publisher', 'subscriber')}
        there = {e['gid'] for e in endpoints}
        left = [{'node': e['node'] or 'an undiscovered node', 'kind': e['kind'], 'at_s': c['t_s']}
                for c in self._recording['changes'] if c['change'] == 'disappeared'
                and (e := c.get('endpoint')) and e['topic'] == topic and e['gid'] not in there]
        unheard = self._why_unheard(topic)
        # Silence that this tool may have caused itself says nothing.
        gap_s = None if unheard else round(longest_silence(self._recording, topic), 3)
        result = {
            'topic': topic,
            'types': types,
            'publishers': users['publisher'],
            'subscribers': users['subscriber'],
            'left': left or None,
            'rate_hz': rate['rate_hz'],
            'messages_received': rate['received'],
            'messages_missed_by_this_tool': rate['lost'],
            'missed_unknown_because': rate['loss_unknown_because'],
            'messages_perhaps_missed': rate['doubtful'],
            'longest_gap_s': gap_s,
            'header_stamp_age_when_sent_s': self._stamp_age(topic),
        }
        return (
            {key: value for key, value in result.items()
             if value is not None or key in ('rate_hz', 'longest_gap_s')},
            f'{topic}: publishers: {len(users["publisher"])}, '
            f'subscribers: {len(users["subscriber"])}, '
            f'rate: {_number(rate["rate_hz"], "Hz")}, longest gap: {_number(gap_s, "s")}')

    def _why_unheard(self, topic):
        """Return why this tool may not have heard what was sent on a topic, or None."""
        return (self._recording['topics'].get(topic, {}).get('problem')
                or why_unheard(self._recording))

    def _stamp_age(self, topic):
        ages_s = [(sent - stamp) / 1e9 for _, sent, _, stamp
                  in self._recording['topics'].get(topic, {}).get('messages', [])
                  if stamp is not None]
        if not ages_s:
            return 'no message with a header stamp was received'
        if any(e['topic'] == CLOCK_TOPIC for e in seen_endpoints(self._recording)):
            return f'unknown: something uses {CLOCK_TOPIC}, so stamps may be in simulated time'
        return {'median': round(median(ages_s), 3), 'max': round(max(ages_s), 3)}

    def _get_frame(self, name):
        child = self._names.find('frame', name)
        recording = self._recording
        expected = next(
            (f for f in self._manifest['frames'] if f.get('child') == child), {'child': child})
        heard_on = heard_frames(recording).get(child, set())
        topic = next((t for t in TF_TOPICS if t in heard_on), frame_topic(expected))
        parents = received_parents(recording).get(child, [])
        problem = hearing_problem(topic, recording)
        result = {
            'frame': child,
            'arrived': bool(heard_on),
            'parents': parents,
            'topic': topic,
            # ROS doesn't say which node sent a transform.
            'nodes_publishing_on_topic': sorted({
                e['node'] or 'an undiscovered node' for e in recording['endpoints']
                if (e['kind'], e['topic']) == ('publisher', topic)}),
            **({'may_have_been_missed_because': problem} if problem else {}),
        }
        worst_s = interval_s = None
        if topic == '/tf_static' and 'max_age_s' not in expected:
            result['age'] = 'none: a static frame is sent once and does not age'
        elif heard_on:
            links = find_links({**recording, 'endpoints': seen_endpoints(recording)},
                               self._manifest)
            unknown = why_age_unknown(expected, recording, links)
            if unknown:
                result['age'] = f'unknown: {unknown}'
            else:
                # The limit decides only for how long the frame was too old, not how old it was.
                age = measure_age(child, expected.get('max_age_s', 1), recording,
                                  frame_owners(self._manifest))
                worst_s = age['worst_age_s']
                result['worst_age_s'] = worst_s
                result['stamp_age_when_sent_s'] = round(median(stamp_ages_s(child, recording)), 3)
                # Each of them may have made the frame younger.
                result['transforms_missed_by_this_tool'] = (
                    'unknown' if age['missed'] is None else age['missed'])
            intervals_s = update_intervals_s(child, topic, recording)
            if intervals_s:
                interval_s = round(median(intervals_s), 3)
                result['median_update_interval_s'] = interval_s
                result['longest_update_interval_s'] = round(max(intervals_s), 3)
        return result, (
            f'{child}: parent: {" and ".join(p or "(no name)" for p in parents) or "none"}, '
            f'worst age: {_number(worst_s, "s")}, update interval: {_number(interval_s, "s")}')


def _user(endpoint, with_type):
    """
    Describe a publisher or subscriber, with the QoS settings that ROS compares.

    Apart from reliability and durability, those at their default are left out.
    """
    qos = endpoint['qos']
    user = {'node': endpoint['node'] or 'an undiscovered node',
            'reliability': qos['reliability'], 'durability': qos['durability']}
    if with_type:
        user['type'] = endpoint['type']
    if qos.get('liveliness', 'automatic') != 'automatic':
        user['liveliness'] = qos['liveliness']
    for setting in ('deadline', 'lifespan', 'liveliness_lease'):
        if qos.get(f'{setting}_ns', 0) not in NO_LIMIT:
            user[f'{setting}_s'] = qos[f'{setting}_ns'] / 1e9
    return user


def _number(value, unit):
    return 'unknown' if value is None else f'{value:.2f} {unit}'


def dump(result):
    """Return a result as the LLM sees it."""
    return json.dumps(result, ensure_ascii=False)


def _trim(result):
    """Shorten the longest lists until the result is small enough, and say what was left out."""
    lists = {key: list(value) for key, value in result.items() if isinstance(value, list)}
    trimmed = {**result, **lists}
    while len(dump(trimmed)) > MAX_CHARS and any(lists.values()):
        key = max(lists, key=lambda k: len(dump(lists[k])))
        lists[key].pop()
        trimmed['left_out'] = {
            k: f'{len(result[k]) - len(kept)} of {len(result[k])}'
            for k, kept in lists.items() if len(kept) < len(result[k])}
    return trimmed
