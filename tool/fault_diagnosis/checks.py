"""Compares a recording with the manifest. Every check gives one measurement."""

ENDPOINTS = [
    # Manifest field, endpoint kind, and how to say that a node has one or doesn't.
    ('publishers', 'publisher', 'publishes', 'does not publish'),
    ('subscribers', 'subscriber', 'subscribes to', 'does not subscribe to'),
]


def measure(recording, manifest):
    """Return the measurements, with IDs M1, M2, ... in manifest order."""
    measurements = _nodes(recording, manifest) + _endpoints(recording, manifest)
    return [{'id': f'M{i}', **m} for i, m in enumerate(measurements, start=1)]


def _nodes(recording, manifest):
    running = set(recording['nodes'])
    return [
        _presence(
            'node_running', node, node in running,
            manifest_entry=f'nodes: {node}',
            reason=f'{node} is running' if node in running else f'{node} is not running',
            proves={'fault_type': 'dead_node', 'location': node})
        for node in manifest['nodes']]


def _endpoints(recording, manifest):
    live = {(e['kind'], e['node'], e['topic']) for e in recording['endpoints']}
    measurements = []
    for topic, expected in manifest['topics'].items():
        for field, kind, has, lacks in ENDPOINTS:
            for node in expected.get(field, []):
                present = (kind, node, topic) in live
                measurements.append(_presence(
                    f'{kind}_exists', node, present,
                    topic=topic,
                    manifest_entry=f'topics.{topic}.{field}: {node}',
                    reason=f'{node} {has if present else lacks} {topic}',
                    # An endpoint whose node was never discovered could be the missing one.
                    certain=(kind, None, topic) not in live))
    return measurements


def _presence(check, node, present, *, manifest_entry, reason, topic=None, proves=None,
              certain=True):
    return {
        'check': check,
        'node': node,
        'topic': topic,
        'status': 'passed' if present else 'failed',
        'value': 'present' if present else 'absent',
        'limit': 'present',
        'manifest_entry': manifest_entry,
        'reason': reason,
        'label': None if present else 'confirmed' if certain else 'suspected',
        # The fault that this failure proves by itself, if any.
        'proves': None if present else proves,
    }
