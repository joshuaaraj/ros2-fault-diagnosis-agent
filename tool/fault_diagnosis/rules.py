"""The rules: turn failed checks into root causes, dismissed symptoms and what is left over."""
from fault_diagnosis import dataflow
from fault_diagnosis.checks import fault


def apply_rules(measurements, links):
    """Diagnose from the measurements, and the links between nodes and topics."""
    failed = [m for m in measurements if m['status'] == 'failed']
    disturbed = _disturbed(failed, links)
    downstream = _without_loops(disturbed)
    causes, dismissed = [], []
    for find in (_absent_nodes, _wrong_topics, _qos_mismatches, _unresponsive_nodes,
                 _slow_publishers):
        handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
        # What another violation may have caused can't be a cause of its own.
        for cause, symptoms in find(
                [m for m in failed if m['id'] not in handled | set(disturbed)]):
            causes.append({
                **cause,
                'label': label(cause, measurements),
                'should_recover': [m['id'] for m, _ in symptoms],
            })
            dismissed += [{'measurement': m['id'], 'reason': reason} for m, reason in symptoms]
    for cause in causes:
        fixed = {*cause['evidence'], *cause['should_recover']}
        cause['should_recover'] += [
            i for i, upstream in downstream.items() if upstream.keys() & fixed]
    handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
    unexplained = [m['id'] for m in failed if m['id'] not in handled | set(downstream)]
    origins = {i for cause in causes for i in cause['evidence']} | set(unexplained)
    reasons = {m['id']: m['reason'] for m in failed}
    for i, upstream in downstream.items():
        origin = min(upstream, key=lambda j: (j not in origins, len(upstream[j])))
        route = ' -> '.join(name for _, name in upstream[origin])
        dismissed.append({
            'measurement': i, 'reason': f'downstream of {origin} ({reasons[origin]}): {route}'})
    return {
        'outcome': outcome(causes, unexplained),
        'root_causes': causes,
        'unexplained_violations': unexplained,
        'dismissed_symptoms': dismissed,
    }


def _disturbed(failed, links):
    """Map each violation that others may have caused to those others, and the way from each."""
    found = {}
    for m in failed:
        ways = {other['id']: way for other in failed
                if other is not m and (way := _path(other, m, links))}
        if ways:
            found[m['id']] = ways
    return found


def _without_loops(disturbed):
    """
    Leave out what goes round in a loop.

    There, two violations can each have caused the other, so neither is known to be a symptom.
    """
    one_way = {
        i: {other: way for other, way in ways.items() if i not in disturbed.get(other, ())}
        for i, ways in disturbed.items()}
    return {i: ways for i, ways in one_way.items() if ways}


def _path(violation, other, links):
    """Return the way from what a violation disturbs to the other violation, or None."""
    # Only a rate depends on what is upstream. Endpoints and QoS are what they are.
    if other['check'] != 'min_rate':
        return None
    if violation['check'] in ('min_rate', 'publisher_exists'):
        start = dataflow.topic(violation['topic'])
    elif violation['check'] == 'qos_compatible':
        start = dataflow.node(violation['subscriber'])
    else:
        start = dataflow.node(violation['node'])
    return dataflow.find_path(links, start, dataflow.topic(other['topic']))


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
        # One of several candidates may be a topic the node should use, so its QoS still counts.
        used = {name for m in evidence if m['only_candidate'] for name in m['used_instead']}
        yield _cause('wrong_remap', node, topic, evidence, _name_advice(node)), [
            (m, f'{node} may be using {m["topic"]} by mistake')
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


def _unresponsive_nodes(failed):
    by_node = {}
    for m in _of('min_rate', failed):
        if m['unresponsive']:
            by_node.setdefault(m['node'], []).append(m)
    for node, evidence in by_node.items():
        advice = (f'check whether {node} is stuck, for example in a callback; a node that is only '
                  'busy, or never spins, does not answer either')
        yield _cause('dead_node', node, None, evidence, advice), []


def _slow_publishers(failed):
    for m in _of('min_rate', failed):
        if not m['node']:
            continue
        if m['silent'] and m['responding']:
            advice = (f'check why {m["node"]} publishes nothing on {m["topic"]}; it answers '
                      'parameter calls, so it has not hung')
        elif m['silent']:
            advice = (f'check whether {m["node"]} has stopped responding; it is running but '
                      f'publishes nothing on {m["topic"]}')
        else:
            advice = (f'check the rate that {m["node"]} is set to publish {m["topic"]} at, '
                      'and whether it is overloaded')
        yield _cause('slow_publisher', m['node'], m['topic'], [m], advice), []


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
