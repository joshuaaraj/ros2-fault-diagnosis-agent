"""Compares a recording with the manifest. Every check gives one measurement."""
import math
from collections import Counter

from fault_diagnosis.dataflow import ROS_TOPICS, find_links, inputs
from fault_diagnosis.rates import OUT_OF_ORDER, measure_rates, publishers, silent

TF_TOPICS = {'/tf', '/tf_static'}

ENDPOINTS = [
    # Manifest field, endpoint kind, and how to say that a node has one or doesn't.
    ('publishers', 'publisher', 'publishes', 'does not publish'),
    ('subscribers', 'subscriber', 'subscribes to', 'does not subscribe to'),
]

# QoS setting: what a weak publisher offers, and what a demanding subscriber asks for.
# The two together are incompatible.
QOS_SETTINGS = {
    'reliability': ('best_effort', 'reliable'),
    'durability': ('volatile', 'transient_local'),
}


def measure(recording, manifest):
    """Return the measurements, with IDs M1, M2, ...: nodes, endpoints, QoS pairs, rates."""
    measurements = [
        *_nodes(recording, manifest),
        *_endpoints(recording, manifest),
        *_qos_pairs(recording, manifest),
        *_min_rates(recording, manifest),
    ]
    return [{'id': f'M{i}', **m} for i, m in enumerate(measurements, start=1)]


def fault(fault_type, location, topic=None):
    return {'fault_type': fault_type, 'location': location, 'topic': topic}


def _nodes(recording, manifest):
    running = set(recording['nodes'])
    measurements = []
    for node in manifest['nodes']:
        alias = None if node in running else _alias(node, recording, manifest)
        if node in running:
            reason = f'{node} is running'
        elif alias:
            reason = f'{node} is running under the name {alias}, which has its endpoints'
        else:
            reason = f'{node} is not running'
        measurements.append(_presence(
            'node_running', node, node in running,
            manifest_entry=f'nodes: {node}',
            reason=reason,
            used_instead=[alias] if alias else [],
            only_candidate=alias is not None,
            proves=fault('wrong_remap' if alias else 'dead_node', node)))
    return measurements


def _alias(node, recording, manifest):
    """
    Return the listed name that an absent node is running under, or None.

    That name must have all of the absent node's endpoints, at least one of which isn't its
    own. It must also be in use twice, or have none of its own endpoints: otherwise it may be
    a single node that has grown extra ones. An unlisted name proves nothing: the manifest
    doesn't say what that node is.
    """
    expected = _expected_endpoints(manifest)
    live = Counter((e['kind'], e['node'], e['topic']) for e in recording['endpoints'])
    wanted = {(kind, topic) for kind, owner, topic in expected if owner == node}
    names = Counter(recording['nodes'])
    for name in manifest['nodes']:
        own = {(kind, topic) for kind, owner, topic in expected if owner == name}
        replaced = own and not any(live[kind, name, topic] for kind, topic in own)
        if (wanted - own and (names[name] > 1 or names[name] == 1 and replaced)
                and all(live[kind, name, topic] > ((kind, topic) in own)
                        for kind, topic in wanted)):
            return name
    return None


def _endpoints(recording, manifest):
    live = {(e['kind'], e['node'], e['topic']) for e in recording['endpoints']}
    measurements = []
    for topic, expected in manifest['topics'].items():
        for field, kind, has, lacks in ENDPOINTS:
            for node in expected.get(field, []):
                present = (kind, node, topic) in live
                # An endpoint whose node was never discovered could be the missing one.
                certain = (kind, None, topic) not in live
                used, only_candidate = [], False
                if not present:
                    used, only_candidate = _used_instead(kind, node, topic, recording, manifest)
                reason = f'{node} {has if present else lacks} {topic}'
                if used:
                    reason += f', but {has} {" and ".join(used)}'
                measurements.append(_presence(
                    f'{kind}_exists', node, present,
                    topic=topic,
                    manifest_entry=f'topics.{topic}.{field}: {node}',
                    reason=reason,
                    used_instead=used,
                    only_candidate=only_candidate and certain,
                    # Not even an only candidate proves a remap: the node may always use that
                    # topic, and lack this one for another reason.
                    proves=None,
                    certain=certain))
    return measurements


def _used_instead(kind, node, topic, recording, manifest):
    """
    Return the topics a node may be using instead of one it lacks, and whether only one can be.

    A remap changes a topic's name but not its type, so only a topic of the intended type counts.
    """
    intended = {t for k, n, t in _expected_endpoints(manifest) if (k, n) == (kind, node)}
    # What an absent node does under this node's name is not this node's doing.
    borrowed = {
        t for k, n, t in _expected_endpoints(manifest)
        if k == kind and n in manifest['nodes'] and n not in recording['nodes']
        and _alias(n, recording, manifest) == node}
    intended_type = manifest['topics'][topic].get('type')
    own = Counter((e['topic'], e['type']) for e in recording['endpoints']
                  if (e['kind'], e['node']) == (kind, node))
    used = sorted({
        t for (t, type_), count in own.items()
        # A second endpoint on an intended topic may be the missing one.
        if (t not in intended or count > 1)
        and t not in ROS_TOPICS | TF_TOPICS | borrowed
        and intended_type in (None, type_)})
    missing = [
        t for t in intended - {t for t, _ in own}
        if intended_type is None or manifest['topics'][t].get('type') in (None, intended_type)]
    if len(used) < len(missing):
        return [], False
    only_candidate = (intended_type is not None and len(used) == len(missing) == 1
                      and used[0] not in intended)
    return used, only_candidate


def _expected_endpoints(manifest):
    return {(kind, node, topic) for topic, expected in manifest['topics'].items()
            for field, kind, *_ in ENDPOINTS for node in expected.get(field, [])}


def _qos_pairs(recording, manifest):
    """Judge each pair by ROS's own result. The manifest only decides which side is wrong."""
    endpoints = {e['gid']: e for e in recording['endpoints']}
    measurements = []
    for pair in recording['qos_pairs']:
        publisher, subscriber = endpoints[pair['publisher']], endpoints[pair['subscriber']]
        if pair['compatibility'] == 'error':
            measurements += _incompatible(pair, publisher, subscriber, manifest)
        # A topic that the manifest leaves out is only worth a line if it is broken.
        elif publisher['topic'] in manifest['topics']:
            if pair['compatibility'] == 'ok':
                status = 'passed'
                reason = (f'{_named(publisher)} and {_named(subscriber)} have compatible QoS on '
                          f'{publisher["topic"]}')
            else:
                status, reason = 'undetermined', _ros_says(pair, publisher, subscriber)
            measurements.append(_qos_measurement(
                publisher, subscriber, status=status, reason=reason))
    return measurements


def _incompatible(pair, publisher, subscriber, manifest):
    topic = publisher['topic']
    listed = _listed_nodes(manifest)
    measurements = []
    for setting, (weak, strong) in QOS_SETTINGS.items():
        if (publisher['qos'][setting], subscriber['qos'][setting]) != (weak, strong):
            continue
        intended = manifest['topics'].get(topic, {}).get(setting)
        # The manifest says what publishers offer, and a subscriber may ask for no more.
        wrong = {weak: subscriber['node'], strong: publisher['node'], None: None}[intended]
        provable = wrong and {publisher['node'], subscriber['node']} <= listed
        measurements.append(_qos_measurement(
            publisher, subscriber,
            status='failed',
            node=wrong,
            setting=setting,
            intended=intended,
            manifest_entry=f'topics.{topic}.{setting}: {intended}' if intended else None,
            reason=f'{_named(publisher)} offers {weak} on {topic} but {_named(subscriber)} '
                   f'asks for {strong}, so no data passes between them',
            proves=fault('qos_mismatch', wrong, topic) if provable else None))
    # ROS also compares settings that a manifest can't state, such as deadlines.
    if pair['reason'].count('ERROR:') > len(measurements) or not measurements:
        measurements.append(_qos_measurement(
            publisher, subscriber,
            status='failed',
            reason=_ros_says(pair, publisher, subscriber)))
    return measurements


def _qos_measurement(publisher, subscriber, *, status, reason, node=None, setting=None,
                     intended=None, manifest_entry=None, proves=None):
    return {
        'check': 'qos_compatible',
        # The side that the manifest says is wrong, if it does.
        'node': node,
        'topic': publisher['topic'],
        'publisher': publisher['node'],
        'subscriber': subscriber['node'],
        'setting': setting,
        'intended': intended,
        'status': status,
        'value': {'passed': 'compatible', 'failed': 'incompatible'}.get(status, status),
        'limit': 'compatible',
        'manifest_entry': manifest_entry,
        'reason': reason,
        'label': 'confirmed' if status == 'failed' else None,
        'proves': proves,
    }


def _min_rates(recording, manifest):
    rates = measure_rates(recording)
    links = find_links(recording, manifest)
    measurements = []
    clearly_met = set()
    for topic, expected in manifest['topics'].items():
        if 'min_rate_hz' not in expected:
            continue
        rate = rates.get(topic) or silent(topic)
        node = _only_publisher(recording, topic)
        status, reason = _judge_rate(rate, expected['min_rate_hz'], recording)
        quiet = _is_silent(rate)
        responding = recording['responding'].get(node)
        if status == 'failed' and responding is False:
            reason += f', and {node} does not answer parameter calls'
        elif status == 'failed' and responding and quiet:
            reason += f', although {node} answers parameter calls'
        if _clearly_meets(rate, expected['min_rate_hz'], recording):
            clearly_met.add(topic)
        measurements.append({
            'check': 'min_rate',
            # The node that publishes the topic, if there is exactly one.
            'node': node,
            'topic': topic,
            'status': status,
            'value': 'unknown' if rate['rate_hz'] is None else f'{rate["rate_hz"]:.2f} Hz',
            'limit': f'at least {expected["min_rate_hz"]:g} Hz',
            'silent': quiet,
            # Whether the node answered a parameter call, or None if it couldn't be asked.
            'responding': responding,
            # Whether the node neither published anything nor answered. It may only be busy.
            'unresponsive': (quiet and responding is False
                             and not _heard_from(node, recording, rates)),
            'manifest_entry': f'topics.{topic}.min_rate_hz: {expected["min_rate_hz"]:g}',
            'reason': reason,
            'label': None,
            'proves': None,
        })
    for m in measurements:
        if m['status'] != 'failed':
            continue
        m['label'] = 'confirmed'
        # The node may have stopped responding, and a slow input could be the reason. Messages
        # show that a node which couldn't be asked was responding; silence doesn't.
        responsive = m['responding'] or (m['responding'] is None and not m['silent'])
        if (m['node'] and responsive and _publisher_stayed(recording, m['topic'])
                and clearly_met.issuperset(inputs(links, m['node']))):
            m['proves'] = fault('slow_publisher', m['node'], m['topic'])
    return measurements


def _judge_rate(rate, minimum, recording):
    """
    Return the status of a rate, and the reason.

    Where the window starts decides whether it catches one message more or less of each
    publisher, so a rate is only too low if more than that is missing. Doubtful messages can
    neither make a rate pass nor be ruled out, so it is only too low if it would be with them.
    """
    reason = _rate_reason(rate)
    if rate['rate_hz'] is None:
        return 'not_run', reason
    window_s = recording['window_s']
    messages = rate['received'] + (rate['lost'] or 0)
    if _shortfall(messages, minimum, window_s) <= 0:
        return 'passed', reason
    shortfall = _shortfall(messages + (rate['doubtful'] or 0), minimum, window_s)
    if rate['loss_unknown_because'] or shortfall <= 0:
        return 'not_run', reason
    tolerance = _tolerance(rate, recording)
    if shortfall > tolerance:
        return 'failed', reason
    # If the topic keeps this rate, the shortfall is twice the tolerance by then. That is
    # too much for one message more per publisher to hide.
    needed_s = math.ceil(round(2 * tolerance * window_s / shortfall, 6))
    return 'not_run', (f'{reason}, but a window of {window_s:g} s is too short to tell that from '
                       f'the minimum of {minimum:g} Hz; try one of {needed_s} s')


def _clearly_meets(rate, minimum, recording):
    """
    Whether a rate would still meet its minimum with one message fewer per publisher.

    Only messages that were received count. A gap in the numbers looks like messages that this
    tool missed, but it could also lie between two publishers, one of them not in the graph.
    """
    if rate['loss_unknown_because'] == OUT_OF_ORDER:
        # The graph shows too few publishers, so nobody knows how many messages to allow for.
        return False
    spare = -_shortfall(rate['received'], minimum, recording['window_s'])
    return spare >= _tolerance(rate, recording)


def _shortfall(messages, minimum, window_s):
    """Return how many messages are missing from what the minimum asks for."""
    # Rounded, so that 0.07 Hz * 100 s is 7 messages and not a little more.
    return round(minimum * window_s - messages, 6)


def _tolerance(rate, recording):
    """Return how many messages the start of the window can add or hide: one per publisher."""
    return max(1, len(publishers(recording, rate['topic'])))


def _is_silent(rate):
    # Doubtful messages may have been sent after all.
    return rate['rate_hz'] == 0 and not rate['doubtful']


def _rate_reason(rate):
    topic, hz, unknown = rate['topic'], rate['rate_hz'], rate['loss_unknown_because']
    if hz is None:
        return f'the rate of {topic} is unknown: {unknown}'
    if unknown:
        return (f'{topic} was received at {hz:.2f} Hz, but how many messages this tool missed '
                f'is unknown: {unknown}')
    if _is_silent(rate):
        return f'{topic} is silent'
    reason = f'{topic} is published at {hz:.2f} Hz'
    if rate['doubtful']:
        reason += ' or more'
    if rate['corrected']:
        reason += (f', corrected for the {rate["lost"]} of {rate["received"] + rate["lost"]} '
                   'messages that this tool missed')
    if rate['doubtful']:
        reason += (f', not counting {rate["doubtful"]} that its sequence numbers skip: this tool '
                   'may have missed them, or the gap lies between two publishers')
    return reason


def _only_publisher(recording, topic):
    found = [e['node'] for e in recording['endpoints']
             if (e['kind'], e['topic']) == ('publisher', topic)]
    return found[0] if len(found) == 1 else None


def _heard_from(node, recording, rates):
    """Whether a message in the window came from this node, as far as the graph shows."""
    return any(rate['received']
               and {e['node'] for e in publishers(recording, topic).values()} == {node}
               for topic, rate in rates.items())


def _publisher_stayed(recording, topic):
    """Whether the publishers of a topic were the same all through the window."""
    changed = {c['endpoint']['gid'] for c in recording['changes'] if 'endpoint' in c}
    return not changed & publishers(recording, topic).keys()


def _ros_says(pair, publisher, subscriber):
    return (f'ROS says of {_named(publisher)} and {_named(subscriber)} on '
            f'{publisher["topic"]}: {pair["reason"].rstrip(";")}')


def _named(endpoint):
    return endpoint['node'] or f'an undiscovered {endpoint["kind"]}'


def _listed_nodes(manifest):
    """Return every node that the manifest names."""
    return set(manifest['nodes']) | {node for _, node, _ in _expected_endpoints(manifest)}


def _presence(check, node, present, *, manifest_entry, reason, used_instead, only_candidate,
              proves, topic=None, certain=True):
    return {
        'check': check,
        'node': node,
        'topic': topic,
        'status': 'passed' if present else 'failed',
        'value': 'present' if present else 'absent',
        'limit': 'present',
        'manifest_entry': manifest_entry,
        'reason': reason,
        # The other names that the node or endpoint may be using.
        'used_instead': used_instead,
        # Whether there is one such name, and it is not one the node is meant to use anyway.
        'only_candidate': only_candidate,
        'label': None if present else 'confirmed' if certain else 'suspected',
        # The fault that this failure proves by itself, if any.
        'proves': None if present else proves,
    }
