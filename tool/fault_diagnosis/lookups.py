"""
What an LLM can look up in a recording. A result holds measurements, never a verdict or a hint.
"""
import json
from statistics import median

from fault_diagnosis.blind_spots import seen_endpoints, why_unheard
from fault_diagnosis.checks import frame_owners, hearing_problem, listed_nodes
from fault_diagnosis.dataflow import (
    CLOCK_TOPIC, LOG_TOPIC, ROS_TOPICS, TF_TOPICS, find_links, frame_topic)
from fault_diagnosis.frames import (
    heard_frames, measure_age, received_parents, stamp_ages_s, update_intervals_s)
from fault_diagnosis.names import UnknownName
from fault_diagnosis.rates import longest_silence, measure_rates, unseen
from fault_diagnosis.simulated_time import why_age_unknown

# About 1,000 tokens.
MAX_CHARS = 3000

# How much of a parameter's value or a log entry's text is given.
MAX_VALUE_CHARS = 200
MAX_LOG_ENTRIES = 20

# ROS's own numbers, the least severe first.
LEVELS = {'debug': 10, 'info': 20, 'warn': 30, 'error': 40, 'fatal': 50}

# Durations that mean "no limit", in nanoseconds.
NO_LIMIT = (0, 2**63 - 1)


def _tool(name, description, required=None, optional=None):
    """Describe a tool. Its arguments are given as JSON schemas by name."""
    required, optional = required or {}, optional or {}
    return {
        'name': name,
        'description': description,
        'parameters': {
            'type': 'object',
            'properties': {**required, **optional},
            'required': list(required),
        },
    }


def _text(meaning, **limits):
    return {'type': 'string', 'description': meaning, **limits}


TOOLS = [
    _tool('list_nodes',
          'List every live node, whether the manifest lists it if there is one, and any node that '
          'joined or left during the recording.'),
    _tool('get_node',
          'Get the topics that a node publishes and subscribes to, except /rosout and '
          '/parameter_events, which every node has, and whether it answered a parameter call '
          '(null if it could not be asked).',
          {'node': _text('Full name of the node')}),
    _tool('get_topic',
          "Get a topic's type, its publishers and subscribers with their QoS, the rate at which "
          'it was sent, the longest gap between messages, and how old header stamps were when '
          'sent.',
          {'topic': _text('Full name of the topic')}),
    _tool('get_frame',
          "Get a TF frame's parent, the nodes that publish on its topic, the age of its "
          'transforms and the interval between updates.',
          {'child': _text('Name of the child frame')}),
    _tool('get_parameters',
          "Get the names and values of a node's parameters. Values longer than "
          f'{MAX_VALUE_CHARS} characters are cut.',
          {'node': _text('Full name of the node')}),
    _tool('get_logs',
          'Get what nodes logged to /rosout, the most severe entries first, and then the earliest. '
          'Repeats are counted as one entry. At most '
          f'{MAX_LOG_ENTRIES} entries are given, and texts longer than {MAX_VALUE_CHARS} '
          'characters are cut. Times are in seconds from the start of the observed window; a '
          'negative one is from shortly before it.',
          optional={
              'node': _text('Full name of the node. Leave it out for all nodes'),
              'min_level': _text('The least severe level to include. Leave it out for all levels',
                                 enum=list(LEVELS))}),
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
        required, possible = (tool['parameters'][key] for key in ('required', 'properties'))
        # Some models give null for an argument that they mean to leave out.
        arguments = {key: value for key, value in arguments.items()
                     if value is not None or key not in possible or key in required}
        if not set(required) <= set(arguments) <= set(possible):
            raise LookupFailed(f'{name} takes ' + (
                f'exactly one argument, {required[0]}' if required
                else f'only the arguments {" and ".join(possible)}, both optional' if possible
                else 'no arguments'))
        try:
            result, summary = getattr(self, f'_{name}')(**arguments)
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

    def _get_node(self, node):
        node = self._names.find('node', node)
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

    def _get_topic(self, topic):
        topic = self._names.find('topic', topic)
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
            'messages_received_by_this_tool': rate['received'],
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

    def _get_frame(self, child):
        child = self._names.find('frame', child)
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

    def _get_parameters(self, node):
        node = self._names.find('node', node)
        answered = self._recording['responding'].get(node)
        result = {'node': node, 'answered_parameter_call': answered}
        found = self._recording.get('parameters', {}).get(node)
        if found is None:
            return (
                {**result, 'parameters': None, 'unknown_because': self._why_no_parameters(node)},
                f'{node}: parameters: unknown')
        result['parameters'] = [{'name': name, 'value': _cut(parameter['value'])}
                                for name, parameter in found.items()]
        # A node gives no values at all if it can't give one of them. Otherwise at least
        # use_sim_time, which every node has, is set.
        if found and all(parameter['value'] is None for parameter in found.values()):
            result['values_unknown_because'] = 'it gave the names, but no values'
        return (
            result,
            f'{node}: parameters: {len(found)}')

    def _why_no_parameters(self, node):
        if node not in self._recording['nodes']:
            return 'it was not in the graph when nodes were asked'
        if node not in self._recording.get('parameters', {}):
            return 'this recording holds no parameters'
        return {
            True: 'it answered, but did not give them in time',
            False: 'it did not answer a parameter call',
            None: 'it could not be asked',
        }[self._recording['responding'][node]]

    def _get_logs(self, node=None, min_level=None):
        if node is not None:
            node = self._names.find('node', node)
        level_name = min_level.lower() if isinstance(min_level, str) else min_level
        if level_name not in (None, *LEVELS):
            raise LookupFailed(f'min_level must be one of {", ".join(LEVELS)}, not {min_level!r}')
        about, prefix = ({'node': node}, f'{node}: ') if node else ({}, '')
        log = self._recording['topics'].get(LOG_TOPIC, {'messages': [], 'logs': []})
        if 'logs' not in log:
            unknown = log['problem'] or 'this recording holds no logs'
            return ({**about, 'entries': None, 'unknown_because': unknown},
                    f'{prefix}log entries: unknown')
        least = LEVELS.get(level_name, 0)
        times_s = {}
        for (_, sent_ns, *_), (logger, level, text) in zip(log['messages'], log['logs']):
            if level >= least and (node is None or self._names.logging_node(logger) == node):
                times_s.setdefault((level, logger, text), []).append(
                    round((sent_ns - self._recording['window_start_ns']) / 1e9, 3))
        problem = self._why_unheard(LOG_TOPIC)
        missed = self._rates.get(LOG_TOPIC, {}).get('lost')
        entries = [
            {'level': _level_name(level), 'logger': logger, 'text': _cut(text),
             'count': len(times), 'first_at_s': min(times), 'last_at_s': max(times)}
            for (level, logger, text), times in sorted(
                times_s.items(), key=lambda item: (-item[0][0], min(item[1])))]
        return (
            {**about, 'entries': entries,
             **({'messages_missed_by_this_tool': missed} if missed else {}),
             **({'may_have_been_missed_because': problem} if problem else {})},
            f'{prefix}log entries: {sum(map(len, times_s.values()))}' + (
                f', different: {len(entries)}, most severe: {entries[0]["level"]}'
                if entries else ''))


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


def _level_name(level):
    return next((name for name, number in LEVELS.items() if number == level), f'level {level}')


def _cut(value):
    """Return a value, or the start of it as text if it is long."""
    text = value if isinstance(value, str) else dump(value)
    if len(text) <= MAX_VALUE_CHARS:
        return value
    return f'{text[:MAX_VALUE_CHARS]}... (cut from {len(text)} characters)'


def _number(value, unit):
    return 'unknown' if value is None else f'{value:.2f} {unit}'


def dump(result):
    """Return a result as the LLM sees it."""
    return json.dumps(result, ensure_ascii=False)


def _trim(result):
    """
    Shorten the longest lists until the result is small enough, and say what was left out.

    Log entries are limited in number too.
    """
    lists = {key: value[:MAX_LOG_ENTRIES] if key == 'entries' else list(value)
             for key, value in result.items() if isinstance(value, list)}
    while True:
        left_out = {key: f'{len(result[key]) - len(kept)} of {len(result[key])}'
                    for key, kept in lists.items() if len(kept) < len(result[key])}
        trimmed = {**result, **lists, **({'left_out': left_out} if left_out else {})}
        if len(dump(trimmed)) <= MAX_CHARS or not any(lists.values()):
            return trimmed
        lists[max(lists, key=lambda k: len(dump(lists[k])))].pop()
