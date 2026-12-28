"""Compares a recording with the manifest. Every check gives one measurement."""
from collections import Counter

# Topics that every ROS node brings with it, so a manifest doesn't need to list them.
ROS_TOPICS = {'/rosout', '/parameter_events'}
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
    """Return the measurements, with IDs M1, M2, ... in manifest order."""
    measurements = [
        *_nodes(recording, manifest),
        *_endpoints(recording, manifest),
        *_qos_pairs(recording, manifest),
    ]
    return [{'id': f'M{i}', **m} for i, m in enumerate(measurements, start=1)]


def _nodes(recording, manifest):
    running = set(recording['nodes'])
    measurements = []
    for node in manifest['nodes']:
        alias = None if node in running else _alias(node, recording, manifest)
        if node in running:
            reason = f'{node} is running'
        elif alias:
            reason = f'{node} is running as a second {alias}, which has its endpoints'
        else:
            reason = f'{node} is not running'
        measurements.append(_presence(
            'node_running', node, node in running,
            manifest_entry=f'nodes: {node}',
            reason=reason,
            used_instead=[alias] if alias else [],
            proves={'fault_type': 'wrong_remap' if alias else 'dead_node',
                    'location': node, 'topic': None}))
    return measurements


def _alias(node, recording, manifest):
    """
    Return the listed name that an absent node is running under, or None.

    That name must be in use twice, and have the absent node's endpoints on top of its own.
    An unlisted name proves nothing: the manifest doesn't say what that node is.
    """
    expected = _expected_endpoints(manifest)
    live = Counter((e['kind'], e['node'], e['topic']) for e in recording['endpoints'])
    wanted = [(kind, topic) for kind, owner, topic in expected if owner == node]
    names = Counter(recording['nodes'])
    for name in manifest['nodes']:
        if wanted and names[name] > 1 and all(
                live[kind, name, topic] > ((kind, name, topic) in expected)
                for kind, topic in wanted):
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
                used, unambiguous = [], False
                if not present:
                    used, unambiguous = _used_instead(kind, node, topic, recording, manifest)
                if used:
                    reason = f'{node} {has} {" or ".join(used)} instead of {topic}'
                else:
                    reason = f'{node} {has if present else lacks} {topic}'
                measurements.append(_presence(
                    f'{kind}_exists', node, present,
                    topic=topic,
                    manifest_entry=f'topics.{topic}.{field}: {node}',
                    reason=reason,
                    used_instead=used,
                    proves={'fault_type': 'wrong_remap', 'location': node, 'topic': topic}
                    if unambiguous and certain else None,
                    certain=certain))
    return measurements


def _used_instead(kind, node, topic, recording, manifest):
    """
    Return the topics a node may be using instead of one it lacks, and whether that is certain.

    A remap changes a topic's name but not its type, so only a topic of the intended type counts.
    """
    expected = _expected_endpoints(manifest)
    intended_type = manifest['topics'][topic].get('type')
    own = [e for e in recording['endpoints'] if (e['kind'], e['node']) == (kind, node)]
    used = sorted({
        e['topic'] for e in own
        if (kind, node, e['topic']) not in expected
        and e['topic'] not in ROS_TOPICS | TF_TOPICS
        and intended_type in (None, e['type'])})
    present = {e['topic'] for e in own}
    missing = [
        t for k, n, t in expected
        if (k, n) == (kind, node) and t not in present
        and (intended_type is None
             or manifest['topics'][t].get('type') in (None, intended_type))]
    if len(used) < len(missing):
        return [], False
    return used, intended_type is not None and len(used) == len(missing) == 1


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
            certain = pair['compatibility'] == 'ok'
            measurements.append(_qos(
                publisher, subscriber,
                status='passed' if certain else 'undetermined',
                reason=f'{_named(publisher)} and {_named(subscriber)} have compatible QoS on '
                       f'{publisher["topic"]}' if certain else _ros_says(pair, publisher, subscriber)))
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
        measurements.append(_qos(
            publisher, subscriber,
            status='failed',
            node=wrong,
            setting=setting,
            intended=intended,
            manifest_entry=f'topics.{topic}.{setting}: {intended}' if intended else None,
            reason=f'{_named(publisher)} offers {weak} on {topic} but {_named(subscriber)} '
                   f'asks for {strong}, so no data passes between them',
            proves={'fault_type': 'qos_mismatch', 'location': wrong, 'topic': topic}
            if provable else None))
    # ROS also compares settings that a manifest can't state, such as deadlines.
    if pair['reason'].count('ERROR:') > len(measurements) or not measurements:
        measurements.append(_qos(
            publisher, subscriber, status='failed', reason=_ros_says(pair, publisher, subscriber)))
    return measurements


def _qos(publisher, subscriber, *, status, reason, node=None, setting=None, intended=None,
         manifest_entry=None, proves=None):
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


def _ros_says(pair, publisher, subscriber):
    return (f'ROS says of {_named(publisher)} and {_named(subscriber)} on '
            f'{publisher["topic"]}: {pair["reason"].rstrip(";")}')


def _named(endpoint):
    return endpoint['node'] or f'an undiscovered {endpoint["kind"]}'


def _listed_nodes(manifest):
    """Return every node that the manifest names."""
    return set(manifest['nodes']) | {node for _, node, _ in _expected_endpoints(manifest)}


def _presence(check, node, present, *, manifest_entry, reason, used_instead, proves,
              topic=None, certain=True):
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
        'label': None if present else 'confirmed' if certain else 'suspected',
        # The fault that this failure proves by itself, if any.
        'proves': None if present else proves,
    }
