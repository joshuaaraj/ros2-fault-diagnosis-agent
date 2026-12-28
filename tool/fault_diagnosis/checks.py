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
    """Return the measurements, with IDs M1, M2, ...: nodes, then endpoints, then QoS pairs."""
    measurements = [
        *_nodes(recording, manifest),
        *_endpoints(recording, manifest),
        *_qos_pairs(recording, manifest),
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
                    proves=fault('wrong_remap', node, topic)
                    if unambiguous and certain else None,
                    certain=certain))
    return measurements


def _used_instead(kind, node, topic, recording, manifest):
    """
    Return the topics a node may be using instead of one it lacks, and whether that is certain.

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
    certain = (intended_type is not None and len(used) == len(missing) == 1
               and used[0] not in intended)
    return used, certain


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
