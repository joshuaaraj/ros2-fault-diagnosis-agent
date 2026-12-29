"""Compares a recording with what is expected of it. Every check gives one measurement."""
import math
from collections import Counter

from fault_diagnosis.dataflow import ROS_TOPICS, TF_TOPICS, find_links, frame_topic, inputs
from fault_diagnosis.frames import (
    ALLOWED_SHARE, describe, heard_frames, measure_age, received_parents, recently_heard)
from fault_diagnosis.blind_spots import NAMELESS, names_hidden, seen_endpoints, why_unheard
from fault_diagnosis.orphans import measure_publishers
from fault_diagnosis.rates import (
    OUT_OF_ORDER, is_silent, longest_silence, measure_rates, publishers, rate_reason,
    steady_to_the_end, unseen)
from fault_diagnosis.simulated_time import why_age_unknown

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

SKIPPED = ('the sequence numbers skip messages, which this tool may have missed or which lie '
           'between two publishers')


def measure(recording, manifest, links):
    """
    Return the measurements, with IDs M1, M2, ...: nodes, endpoints, QoS pairs, rates, frames,
    and the parents of frames. Without a manifest, topics without a publisher replace the first two.

    `links` are those between nodes, topics and frames.
    """
    rates = measure_rates(recording)
    signs_of_life = _signs_of_life(recording, manifest, rates)
    outputs = [
        *_min_rates(recording, manifest, rates, signs_of_life),
        *_frames(recording, manifest, signs_of_life),
    ]
    # Without a manifest, nobody says that a limit is intended, so missing it proves no fault.
    if manifest['given']:
        _prove_faults(outputs, links, recording)
    measurements = [
        *_nodes(recording, manifest),
        *_endpoints(recording, manifest),
        *([] if manifest['given'] else measure_publishers(recording)),
        *_qos_pairs(recording, manifest),
        *outputs,
        *_parents(recording, manifest),
    ]
    return [{'id': f'M{i}', **m} for i, m in enumerate(measurements, start=1)]


def fault(fault_type, location, topic=None, frame=None):
    """`location` is a node, or a list of both nodes of a pair if nothing says which is wrong."""
    return {'fault_type': fault_type, 'location': location, 'topic': topic, 'frame': frame}


def _nodes(recording, manifest):
    running, hidden = set(recording['nodes']), names_hidden(recording)
    measurements = []
    for node in manifest['nodes']:
        if node not in running and hidden:
            measurements.append(_unknown_presence('node_running', node, f'nodes: {node}'))
            continue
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
    hidden = names_hidden(recording)
    measurements = []
    for topic, expected in manifest['topics'].items():
        for field, kind, has, lacks in ENDPOINTS:
            for node in expected.get(field, []):
                present = (kind, node, topic) in live
                if not present and hidden:
                    measurements.append(_unknown_presence(
                        f'{kind}_exists', node, f'topics.{topic}.{field}: {node}', topic))
                    continue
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
        and t not in ROS_TOPICS | borrowed and t not in TF_TOPICS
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
        elif publisher['topic'] in manifest['topics'] or (
                not manifest['given'] and publisher['topic'] not in ROS_TOPICS):
            problem = None
            if pair['compatibility'] == 'ok':
                status = 'passed'
                reason = (f'{_named(publisher)} and {_named(subscriber)} have compatible QoS on '
                          f'{publisher["topic"]}')
            else:
                status, reason = 'not_run', _ros_says(pair, publisher, subscriber)
                problem = f'ROS says: {_verdict(pair)}'
            measurements.append(_qos_measurement(
                publisher, subscriber, status=status, reason=reason, problem=problem))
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
        proves = fault('qos_mismatch', wrong, topic) if provable else None
        if not intended:
            proves = _undecided_mismatch(publisher, subscriber)
        measurements.append(_qos_measurement(
            publisher, subscriber,
            status='failed',
            node=wrong,
            setting=setting,
            intended=intended,
            manifest_entry=f'topics.{topic}.{setting}: {intended}' if intended else None,
            reason=f'{_named(publisher)} offers {weak} on {topic} but {_named(subscriber)} '
                   f'asks for {strong}, so no data passes between them',
            settled_by=[] if intended else [f'topics.{topic}.{setting}'],
            proves=proves))
    # ROS also compares settings that a manifest can't state, such as deadlines.
    if pair['reason'].count('ERROR:') > len(measurements) or not measurements:
        measurements.append(_qos_measurement(
            publisher, subscriber,
            status='failed',
            reason=_ros_says(pair, publisher, subscriber),
            proves=_undecided_mismatch(publisher, subscriber)))
    return measurements


def _undecided_mismatch(publisher, subscriber):
    """Return the fault of a pair if nothing says which side is wrong, or None if one is unknown."""
    sides = list(dict.fromkeys([publisher['node'], subscriber['node']]))
    if None in sides:
        return None
    return fault('qos_mismatch', sides if len(sides) > 1 else sides[0], publisher['topic'])


def _qos_measurement(publisher, subscriber, *, status, reason, node=None, setting=None,
                     intended=None, manifest_entry=None, settled_by=(), proves=None,
                     problem=None):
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
        # Why the check could not be run.
        'problem': problem,
        'value': {'passed': 'compatible', 'failed': 'incompatible'}.get(status, 'unknown'),
        'limit': 'compatible',
        'manifest_entry': manifest_entry,
        'settled_by': list(settled_by),
        'reason': reason,
        'label': 'confirmed' if status == 'failed' else None,
        'proves': proves,
    }


def _min_rates(recording, manifest, rates, signs_of_life):
    measurements = []
    for topic, expected in manifest['topics'].items():
        if 'min_rate_hz' not in expected:
            continue
        rate = rates.get(topic) or unseen(topic, recording)
        status, reason, problem = _judge_rate(rate, expected['min_rate_hz'], recording)
        quiet = is_silent(rate)
        node = _only_publisher(recording, topic) or (
            _only_hung_publisher(recording, topic, signs_of_life) if quiet else None)
        responding = recording['responding'].get(node)
        kept_publishing = (status == 'failed' and not quiet
                           and _too_slow_to_the_end(rate, expected['min_rate_hz'], recording))
        if status == 'failed':
            reason += _answers_reason(recording, topic, quiet)
            if responding is False and kept_publishing:
                reason += ', but it kept publishing to the end of the window'
        limit = f'at least {expected["min_rate_hz"]:g} Hz'
        entry = f'topics.{topic}.min_rate_hz'
        if not manifest['given']:
            limit += f', from {expected["source"]}'
        measurements.append({
            'check': 'min_rate',
            # The node that publishes the topic, if there is exactly one, or else the one of
            # them that may have hung.
            'node': node,
            'topic': topic,
            'status': status,
            # Why the check could not be run, if other topics can share the reason.
            'problem': problem,
            'value': 'unknown' if rate['rate_hz'] is None else f'{rate["rate_hz"]:.2f} Hz',
            'limit': limit,
            'silent': quiet,
            # Whether the node answered a parameter call, or None if it couldn't be asked.
            'responding': responding,
            # Whether it failed, but published steadily and too slowly to the end, so nothing
            # suggests that it hung.
            'kept_publishing': kept_publishing,
            # Every publisher of the topic that did not answer, also if nobody can be blamed.
            'unanswered': _by_answer(recording, _publishing_nodes(recording, topic), False),
            # Whether the node neither published anything nor answered. It may only be busy.
            'unresponsive': (quiet and responding is False
                             and node not in signs_of_life),
            # Whether it is certain that nothing upstream makes this topic too slow.
            'clearly_met': _clearly_meets(rate, expected['min_rate_hz'], recording),
            'manifest_entry': (
                f'{entry}: {expected["min_rate_hz"]:g}' if manifest['given'] else None),
            'settled_by': [] if manifest['given'] else [entry],
            'reason': reason,
            'label': _label(status, manifest),
            'proves': None,
        })
    return measurements


def _frames(recording, manifest, signs_of_life):
    """Judge the age of every listed frame, or only its arrival if it has no maximum age."""
    listed = [f for f in manifest['frames'] if 'child' in f]
    owners = _owners(manifest)
    heard, recent = heard_frames(recording), recently_heard(recording)
    # Simulated time can also come from a node that was there for only part of the window.
    links = find_links({**recording, 'endpoints': seen_endpoints(recording)}, manifest)
    measurements = []
    for expected in listed:
        child, max_age_s = expected['child'], expected.get('max_age_s')
        topic = frame_topic(expected)
        node = expected.get('publisher') or _only_publisher(recording, topic)
        arrived = child in heard
        # That a frame never arrives is clear without a clock.
        unknown = why_age_unknown(expected, recording, links) if arrived and max_age_s else None
        if unknown:
            age, status, problem = None, 'not_run', unknown
        else:
            age = measure_age(child, max_age_s, recording, owners) if max_age_s else None
            status, problem = _judge_frame(arrived, age, max_age_s, topic, recording)
        silent = not arrived if expected.get('static') else child not in recent
        responding = recording['responding'].get(node)
        m = {
            'check': 'frame_arrives' if max_age_s is None else 'max_age',
            # The node that is meant to publish the frame, or else the only one on its topic.
            'node': node,
            'topic': topic,
            'frame': child,
            'static': bool(expected.get('static')),
            'max_age_s': max_age_s,
            # Whether the maximum age is this tool's own, as there is no manifest.
            'default_limit': not manifest['given'],
            'status': status,
            'arrived': arrived,
            **(age or {'old_when_sent': False}),
            # Why the check could not be run.
            'problem': problem,
            # Whether the node has a publisher on the frame's topic at all.
            'has_publisher': any(
                (e['kind'], e['node'], e['topic']) == ('publisher', node, topic)
                for e in recording['endpoints']),
            'silent': silent,
            'responding': responding,
            # Without a known publisher, it could be any of them.
            'unanswered': _by_answer(
                recording, [node] if node else _publishing_nodes(recording, topic), False),
            'unresponsive': silent and responding is False and node not in signs_of_life,
            'clearly_met': status == 'passed' and (
                not (age['over_limit_share'] or age['missed_share'] or age['unseen_share'])
                if age else bool(expected.get('static'))),
            'label': _label(status, manifest),
            'proves': None,
        }
        measurements.append({**m, **describe([m])})
    return measurements


def _parents(recording, manifest):
    """Compare the parents of each frame that arrived with the one in the manifest."""
    received = received_parents(recording)
    measurements = []
    for expected in manifest['frames']:
        child, parent = expected.get('child'), expected.get('parent')
        if parent is None or child not in received:
            continue
        found = received[child]
        status = 'passed' if found == [parent] else 'failed'
        names = [name or '(no name)' for name in found]
        reason = f'{child} arrived under the parent{"s" if len(found) > 1 else ""} '
        reason += ' and '.join(names)
        if status == 'failed':
            reason += f', not only {parent}' if parent in found else f', not {parent}'
        measurements.append({
            'check': 'frame_parent',
            # ROS doesn't say which node sent a transform, so it need not be the intended one.
            'node': None,
            'topic': frame_topic(expected),
            'frame': child,
            'parents': found,
            'status': status,
            'value': ', '.join(names),
            'limit': parent,
            'manifest_entry': f'frames: {child} (parent: {parent})',
            'reason': reason,
            'label': 'confirmed' if status == 'failed' else None,
            'proves': None,
        })
    return measurements


def _label(status, manifest):
    """Label a violation. Without a manifest, the limit that it breaks may not be intended."""
    if status != 'failed':
        return None
    return 'confirmed' if manifest['given'] else 'suspected'


def _judge_frame(arrived, age, max_age_s, topic, recording):
    """Return the status of a frame, and why it couldn't be judged, if so."""
    window_s = recording['window_s']
    if arrived and age is None:
        return 'passed', None
    if arrived and age['over_limit_share'] > ALLOWED_SHARE:
        return 'failed', None
    if arrived and sum(
            age[part] for part in ('over_limit_share', 'missed_share', 'unseen_share')
            ) <= ALLOWED_SHARE:
        return 'passed', None
    problem = _hearing_problem(topic, recording)
    if problem:
        return 'not_run', problem
    if arrived and age['over_limit_share'] + age['missed_share'] > ALLOWED_SHARE:
        return 'not_run', 'this tool may have missed too many transforms to judge the age'
    if arrived or (max_age_s is not None and window_s <= max_age_s):
        # Long enough for the time in question to be a small enough part of it.
        unclear_s = (age['over_limit_share'] + age['unseen_share']) * window_s if arrived else 0
        needed_s = math.ceil(round(max(max_age_s, unclear_s) / ALLOWED_SHARE, 2))
        return 'not_run', (f'a window of {window_s:g} s is too short to tell whether it was too '
                           f'old; try one of {needed_s} s')
    return 'failed', None


def _hearing_problem(topic, recording):
    """Return why this tool may not have heard all that was sent on a TF topic, or None."""
    probed = recording['topics'].get(topic)
    if probed and probed['problem']:
        return probed['problem']
    if probed and 'transforms' not in probed:
        return f'{topic} has the type {probed["type"]}'
    if topic == '/tf_static' and any(
            e['qos']['durability'] != 'transient_local'
            for e in publishers(recording, topic).values()):
        return ('a publisher on /tf_static does not store its messages, so this tool can have '
                'come too late for them')
    return why_unheard(recording)


def _prove_faults(outputs, links, recording):
    """Note which topics and frames fail for a reason of their publisher's own."""
    met = {m['topic'] for m in outputs if m['check'] == 'min_rate' and m['clearly_met']}
    # Other publishers can keep up the rate of /tf while a frame on it is missing.
    met -= {m['topic'] for m in outputs if m['check'] != 'min_rate' and not m['clearly_met']}
    for m in outputs:
        if m['status'] != 'failed' or not m['node']:
            continue
        # The node may have stopped responding, and a slow input could be the reason. Messages
        # show that a node which couldn't be asked was responding; silence doesn't. One that
        # didn't answer may have hung after its messages, unless they went on to the end.
        responsive = (m['responding'] or (m['responding'] is None and not m['silent'])
                      or m.get('kept_publishing'))
        if not responsive or not met.issuperset(inputs(links, m['node'])):
            continue
        if m['check'] == 'min_rate':
            if _publisher_stayed(recording, m['topic']):
                m['proves'] = fault('slow_publisher', m['node'], m['topic'])
        # A stamp that is old when sent may come from the node's input, and so may a pause, even
        # if the input is fast enough on average. A missing static frame is not old.
        elif (m['has_publisher'] and not m['static'] and not m['old_when_sent']
                and not (m['max_age_s'] and any(
                    longest_silence(recording, topic) > m['max_age_s']
                    for topic in inputs(links, m['node'])))
                and _publisher_stayed(recording, m['topic'], m['node'])):
            m['proves'] = fault('stale_tf', m['node'], frame=m['frame'])


def _owners(manifest):
    return {f['child']: f['publisher'] for f in manifest['frames']
            if 'child' in f and 'publisher' in f}


def _judge_rate(rate, minimum, recording):
    """
    Return the status of a rate, the reason, and what kept the check from being run, if so.

    Where the window starts decides whether it catches one message more or less of each
    publisher, so a rate is only too low if more than that is missing. Doubtful messages can
    neither make a rate pass nor be ruled out, so it is only too low if it would be with them.
    """
    reason = rate_reason(rate)
    unknown = rate['loss_unknown_because']
    if rate['rate_hz'] is None:
        return 'not_run', reason, unknown
    window_s = recording['window_s']
    messages = rate['received'] + (rate['lost'] or 0)
    if _shortfall(messages, minimum, window_s) <= 0:
        return 'passed', reason, None
    shortfall = _shortfall(messages + (rate['doubtful'] or 0), minimum, window_s)
    if unknown or shortfall <= 0:
        return 'not_run', reason, unknown or SKIPPED
    tolerance = _tolerance(rate, recording)
    if shortfall > tolerance:
        return 'failed', reason, None
    # If the topic keeps this rate, the shortfall is twice the tolerance by then. That is
    # too much for one message more per publisher to hide.
    needed_s = math.ceil(round(2 * tolerance * window_s / shortfall, 6))
    return 'not_run', (f'{reason}, but a window of {window_s:g} s is too short to tell that from '
                       f'the minimum of {minimum:g} Hz; try one of {needed_s} s'), None


def _too_slow_to_the_end(rate, minimum, recording):
    """
    Whether a topic was published steadily to the end, and too slowly also before its last message.

    Otherwise its publisher may have kept its rate, and hung shortly before the end.
    """
    steady = steady_to_the_end(recording, rate['topic'])
    if not steady:
        return False
    last_s, messages = steady
    return _shortfall(messages, minimum, last_s) > _tolerance(rate, recording)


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


def _only_publisher(recording, topic):
    """Return the node that publishes a topic, if exactly one does. It may do so twice."""
    found = _publishing_nodes(recording, topic)
    # Two nodes can share a name, and then nobody knows whose publishers these are.
    shared = len(found) > 1 and recording['nodes'].count(found[0]) > 1
    return found[0] if len(set(found)) == 1 and not shared else None


def _only_hung_publisher(recording, topic, signs_of_life):
    """
    Return the one node among a silent topic's publishers that may have hung, or None.

    All the others must answer. They may be silent on purpose, such as a standby.
    """
    responding = recording['responding']
    doubtful = {node for node in _publishing_nodes(recording, topic) if not responding.get(node)}
    if len(doubtful) != 1:
        return None
    (node,) = doubtful
    return node if responding.get(node) is False and node not in signs_of_life else None


def _publishing_nodes(recording, topic):
    """Return the node of each publisher of a topic. One that was never discovered is None."""
    return [e['node'] for e in recording['endpoints']
            if (e['kind'], e['topic']) == ('publisher', topic)]


def _by_answer(recording, nodes, answered):
    """Return which nodes answered a parameter call, or which didn't."""
    return sorted(node for node in set(nodes) if recording['responding'].get(node) is answered)


def _answers_reason(recording, topic, quiet):
    """Return the end of a reason: which of a topic's publishers answered a parameter call."""
    nodes = _publishing_nodes(recording, topic)
    hung, well = _by_answer(recording, nodes, False), _by_answer(recording, nodes, True)
    hung_do = f'{" and ".join(hung)} {"does" if len(hung) == 1 else "do"}'
    well_answer = f'{" and ".join(well)} {"answers" if len(well) == 1 else "answer"}'
    if hung:
        return f', and {hung_do} not answer parameter calls' + (
            f'; {well_answer}, but sent nothing on it either' if quiet and well else '')
    if quiet and well:
        return f', although {well_answer} parameter calls'
    return ''


def _signs_of_life(recording, manifest, rates):
    """Return the nodes that sent a message in the window, as far as graph and manifest show."""
    owners = _owners(manifest)
    alive = {owners[child] for child in recently_heard(recording) if child in owners}
    for topic, rate in rates.items():
        users = {e['node'] for e in publishers(recording, topic).values()}
        if rate['received'] and len(users) == 1:
            alive |= users
    return alive


def _publisher_stayed(recording, topic, node=None):
    """Whether the publishers of a topic, or a node's, were the same all through the window."""
    changed = {c['endpoint']['gid'] for c in recording['changes'] if 'endpoint' in c}
    return not any(gid in changed and node in (None, e['node'])
                   for gid, e in publishers(recording, topic).items())


def _ros_says(pair, publisher, subscriber):
    return (f'ROS says of {_named(publisher)} and {_named(subscriber)} on '
            f'{publisher["topic"]}: {_verdict(pair)}')


def _verdict(pair):
    return pair['reason'].rstrip(';')


def _named(endpoint):
    return endpoint['node'] or f'an undiscovered {endpoint["kind"]}'


def _listed_nodes(manifest):
    """Return every node that the manifest names."""
    return set(manifest['nodes']) | {node for _, node, _ in _expected_endpoints(manifest)}


def _unknown_presence(check, node, manifest_entry, topic=None):
    """Return the measurement of a node or endpoint that this tool can't tell the absence of."""
    return {
        **_presence(check, node, False, manifest_entry=manifest_entry, used_instead=[],
                    only_candidate=False, proves=None, topic=topic,
                    reason=f'{node}{f" on {topic}" if topic else ""} may be there: {NAMELESS}'),
        'status': 'not_run',
        'value': 'unknown',
        'problem': NAMELESS,
        'label': None,
    }


def _presence(check, node, present, *, manifest_entry, reason, used_instead, only_candidate,
              proves, topic=None, certain=True):
    return {
        'check': check,
        'node': node,
        'topic': topic,
        'status': 'passed' if present else 'failed',
        # Why the check could not be run.
        'problem': None,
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
