"""The rules: turn failed checks into root causes, dismissed symptoms and what is left over."""


def apply_rules(measurements):
    failed = [m for m in measurements if m['status'] == 'failed']
    dead = {m['node']: m for m in failed if m['check'] == 'node_running'}
    own_endpoints = [m for m in failed
                     if m['check'] != 'node_running' and m['node'] in dead]
    explained = [*dead.values(), *own_endpoints]
    causes = [{
        'fault_type': 'dead_node',
        'location': node,
        'label': label('dead_node', node, measurements),
        'evidence': [m['id']],
        'should_recover': [e['id'] for e in own_endpoints if e['node'] == node],
    } for node, m in dead.items()]
    unexplained = [m['id'] for m in failed if m not in explained]
    return {
        'outcome': outcome(causes, unexplained),
        'root_causes': causes,
        'unexplained_violations': unexplained,
        'dismissed_symptoms': [{
            'measurement': m['id'],
            'reason': f'{m["node"]} is not running, so it has no endpoints',
        } for m in own_endpoints],
    }


def outcome(causes, unexplained):
    if causes:
        return 'partly diagnosed' if unexplained else 'diagnosed'
    return "I don't know" if unexplained else 'no fault found'


def label(fault_type, location, measurements):
    """Return 'confirmed' only if a check proved this fault type at this location."""
    fault = {'fault_type': fault_type, 'location': location}
    return 'confirmed' if any(m['proves'] == fault for m in measurements) else 'suspected'
