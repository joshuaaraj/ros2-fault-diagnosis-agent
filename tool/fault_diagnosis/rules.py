"""The rules: turn failed checks into root causes, dismissed symptoms and what is left over."""
from fault_diagnosis.checks import fault


def apply_rules(measurements):
    failed = [m for m in measurements if m['status'] == 'failed']
    causes, dismissed = [], []
    for find in (_absent_nodes, _wrong_topics, _qos_mismatches):
        handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
        for cause, symptoms in find([m for m in failed if m['id'] not in handled]):
            causes.append({
                **cause,
                'label': label(cause, measurements),
                'should_recover': [m['id'] for m, _ in symptoms],
            })
            dismissed += [{'measurement': m['id'], 'reason': reason} for m, reason in symptoms]
    handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
    unexplained = [m['id'] for m in failed if m['id'] not in handled]
    return {
        'outcome': outcome(causes, unexplained),
        'root_causes': causes,
        'unexplained_violations': unexplained,
        'dismissed_symptoms': dismissed,
    }


# Each rule yields its causes, each with the symptoms it explains and why.

def _absent_nodes(failed):
    for m in _of('node_running', failed):
        node = m['node']
        if m['used_instead']:
            cause = _cause('wrong_remap', node, None, [m], _name_advice(node))
            why = f'{node} is running under another name, so its endpoints are there too'
        else:
            cause = _cause('dead_node', node, None, [m])
            why = f'{node} is not running, so it has no endpoints'
        yield cause, [(e, why) for e in _missing_endpoints(failed) if e['node'] == node]


def _wrong_topics(failed):
    # One node can lack a topic both as publisher and as subscriber. That is still one cause.
    wrong = {}
    for m in _missing_endpoints(failed):
        if m['used_instead']:
            wrong.setdefault((m['node'], m['topic']), []).append(m)
    for (node, topic), evidence in wrong.items():
        # A topic that is only suspected may be one the node should use, so its QoS still counts.
        used = {name for m in evidence if m['proves'] for name in m['used_instead']}
        yield _cause('wrong_remap', node, topic, evidence, _name_advice(node)), [
            (m, f'{node} should not be using {m["topic"]}')
            for m in _of('qos_compatible', failed)
            if m['topic'] in used and node in (m['publisher'], m['subscriber'])]


def _name_advice(node):
    return (f'find where {node} gets the wrong name; it could be a remap or the code, '
            "and this evidence can't tell which")


def _qos_mismatches(failed):
    failed = _of('qos_compatible', failed)
    proven = {}
    for m in failed:
        if m['proves']:
            proven.setdefault((m['node'], m['topic']), []).append(m)
    for (node, topic), evidence in proven.items():
        settings = {m['setting']: m['intended'] for m in evidence}
        (first, value), *others = settings.items()
        advice = f'change the {first} of {node} on {topic} to {value}' + ''.join(
            f', and its {setting} to {value}' for setting, value in others)
        yield _cause('qos_mismatch', node, topic, evidence, advice), [
            (m, f'{node} has the wrong {m["setting"]} on {topic}, whoever it is paired with')
            for m in failed
            if m not in evidence and (m['node'], m['topic']) == (node, topic)
            and m['setting'] in settings]


def _cause(fault_type, location, topic, evidence, advice=None):
    return {
        **fault(fault_type, location, topic),
        'advice': advice,
        'evidence': [m['id'] for m in evidence],
    }


def _of(check, failed):
    return [m for m in failed if m['check'] == check]


def _missing_endpoints(failed):
    return _of('publisher_exists', failed) + _of('subscriber_exists', failed)


def outcome(causes, unexplained):
    if causes:
        return 'partly diagnosed' if unexplained else 'diagnosed'
    return "I don't know" if unexplained else 'no fault found'


def label(cause, measurements):
    """Return 'confirmed' only if a check proved this fault at this node and topic."""
    named = fault(cause['fault_type'], cause['location'], cause['topic'])
    return 'confirmed' if any(m['proves'] == named for m in measurements) else 'suspected'
