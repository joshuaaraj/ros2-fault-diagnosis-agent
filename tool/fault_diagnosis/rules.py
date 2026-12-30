"""The rules: turn failed checks into root causes, dismissed symptoms and what is left over."""
from fault_diagnosis import dataflow
from fault_diagnosis.checks import fault


# Whether a frame is fresh or arrives at all. Its parent is a check of another kind.
FRAME_CHECKS = ('max_age', 'frame_arrives')


def apply_rules(measurements, links, unobserved=False):
    """
    Diagnose from the measurements, and the links between nodes, topics and frames.

    `unobserved` says that the system may have faults that no measurement could show.
    """
    failed = [m for m in measurements if m['status'] == 'failed']
    disturbed = _disturbed(failed, links, _healthy(measurements))
    # What keeps its rate may still say something wrong, so a fault could have got past it.
    possible = _disturbed(failed, links, frozenset())
    loops = _loops(disturbed)
    hung = _hung_in_loops(loops, disturbed, measurements)
    downstream = _downstream(disturbed, hung)
    # What another violation may have caused can't be a cause of its own.
    excluded = {*downstream, *(i for loop in loops for i in loop if i not in hung),
                *_maybe_on_a_wrong_topic(failed)}
    causes, dismissed = [], []
    for find in (_absent_nodes, _wrong_topics, _orphans, _qos_mismatches, _unresponsive_nodes,
                 _slow_nodes, _stale_frames, _slow_publishers):
        handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
        for cause, symptoms in find([m for m in failed if m['id'] not in handled | excluded]):
            doubted = _may_have_a_cause(cause['evidence'], possible, disturbed)
            causes.append({
                **cause,
                'label': 'suspected' if doubted else label(cause, measurements),
                'should_recover': [m['id'] for m, _ in symptoms],
                # The missing manifest entries that would show whether this is the cause.
                'settled_by': settled_by(cause['evidence'], measurements),
            })
            dismissed += [{'measurement': m['id'], 'reason': reason} for m, reason in symptoms]
    for cause in causes:
        fixed = {*cause['evidence'], *cause['should_recover']}
        cause['should_recover'] += [
            i for i, upstream in downstream.items() if upstream.keys() & fixed]
    handled = {i for cause in causes for i in cause['evidence'] + cause['should_recover']}
    unexplained = [m for m in failed if m['id'] not in handled | set(downstream)]
    origins = {i for cause in causes for i in cause['evidence']} | {m['id'] for m in unexplained}
    reasons = {m['id']: m['reason'] for m in failed}
    for i, upstream in downstream.items():
        origin = min(upstream, key=lambda j: (j not in origins, len(upstream[j])))
        route = _route(upstream[origin])
        dismissed.append({
            'measurement': i,
            'reason': f'downstream of {origin} ({reasons[origin]})' + (route and f': {route}')})
    return {
        'outcome': outcome(causes, unexplained, measurements, unobserved),
        'root_causes': causes,
        'unexplained_violations': [m['id'] for m in unexplained],
        # Why the rules can't name the cause of each.
        'unexplained_reasons': [
            {'measurement': m['id'], 'reason': _why_unexplained(m, loops)} for m in unexplained],
        # Violations that can each have caused the others.
        'loops': loops,
        'dismissed_symptoms': dismissed,
    }


def _maybe_on_a_wrong_topic(failed):
    """
    Return the QoS mismatches that may only exist because a node uses a topic by mistake.

    If it is clear which topic that is, the mismatch is a symptom of the wrong remap instead.
    """
    found = set()
    for m in _of('qos_compatible', failed):
        uses = [e for e in _missing_endpoints(failed)
                if m['topic'] in e['used_instead']
                and e['node'] in (m['publisher'], m['subscriber'])]
        if not m['node'] and uses and not any(e['only_candidate'] for e in uses):
            found.add(m['id'])
    return found


def possible_topics(cause, by_id):
    """Return the topics of which any may be the one in a wrong remap, if it isn't clear which."""
    if cause['fault_type'] != 'wrong_remap' or cause['topic']:
        return []
    return by_id[cause['evidence'][0]].get('fits', [])


def settled_by(evidence, measurements):
    """Return the missing manifest entries that would settle the cited violations."""
    return list(dict.fromkeys(entry for m in measurements if m['id'] in evidence
                              for entry in m.get('settled_by', ())))


def _disturbed(failed, links, healthy):
    """Map each violation that others may have caused to those others, and the way from each."""
    found = {}
    for m in failed:
        ways = {other['id']: way for other in failed
                if other is not m and (way := _path(other, m, links, healthy))}
        if ways:
            found[m['id']] = ways
    return found


def _may_have_a_cause(evidence, possible, disturbed):
    """Whether something that isn't their own symptom may have caused these violations after all."""
    return any(i not in disturbed.get(other, ()) for i in evidence for other in possible.get(i, ()))


def _healthy(measurements):
    """Return the topics and frames that no fault can have got past."""
    return {
        _output(m) for m in measurements
        # The rate of a TF topic says nothing about any one of its frames.
        if m.get('clearly_met')
        and (m['check'] in FRAME_CHECKS or m['topic'] not in dataflow.TF_TOPICS)}


def _output(m):
    """Return the topic or frame whose rate or age was measured."""
    return dataflow.frame(m['frame']) if m['check'] in FRAME_CHECKS else dataflow.topic(m['topic'])


def _loops(disturbed):
    """Return each closed loop: violations that lead to one another, so any may be the first."""
    loops = []
    for i, ways in disturbed.items():
        group = {i, *(other for other in ways if i in disturbed.get(other, ()))}
        if len(group) == 1:
            continue
        for loop in [loop for loop in loops if loop & group]:
            loops.remove(loop)
            group |= loop
        loops.append(group)
    order = list(disturbed)
    return [sorted(loop, key=order.index) for loop in loops]


def _hung_in_loops(loops, disturbed, measurements):
    """
    Return the violations of a node that broke its loop: the only one there that doesn't answer.

    A silent input doesn't keep a node from answering, so the loop doesn't explain that. A node
    also counts if what it publishes in the loop could not be checked.
    """
    found = set()
    for loop in loops:
        within = {step for i in loop for other in loop
                  for step in disturbed[i].get(other, ())}
        quiet = [m for m in _outputs(measurements) if _output(m) in within and m['unanswered']]
        if len({node for m in quiet for node in m['unanswered']}) == 1:
            found |= {m['id'] for m in quiet if m['id'] in loop and m['unresponsive']}
    return found


def _downstream(disturbed, hung):
    """
    Map each symptom to the violations that may have caused it, and the way from each.

    Within a loop, nobody knows which came first, unless a hung node broke it.
    """
    one_way = {
        i: {other: way for other, way in ways.items()
            if i not in disturbed.get(other, ()) or (other in hung and i not in hung)}
        for i, ways in disturbed.items()}
    return {i: ways for i, ways in one_way.items() if ways}


def _path(violation, other, links, healthy):
    """Return the way from what a violation disturbs to the other violation, or None."""
    # A wrong parent makes nothing late or missing.
    if violation['check'] == 'frame_parent':
        return None
    # Only rates and frames depend on what is upstream. The other checks are what they are.
    if not _outputs([other]):
        return None
    # Two frames from one node fail together, not one because of the other. So does everything
    # that it sends too rarely, even if some of it leads back to the node.
    if _outputs([violation]) and violation['node'] == other['node'] is not None and (
            {violation['check'], other['check']} <= set(FRAME_CHECKS)
            or _sent_too_rarely(violation) and _sent_too_rarely(other)):
        return None
    # Nobody publishes any frame on a TF topic without a publisher.
    if violation['check'] == 'topic_published' and other['check'] in FRAME_CHECKS and (
            violation['topic'] == other['topic']):
        return [dataflow.topic(other['topic']), _output(other)]
    if _outputs([violation]):
        start = _output(violation)
    elif violation['check'] == 'publisher_exists' and violation['topic'] in dataflow.TF_TOPICS:
        start = dataflow.publication(violation['node'], violation['topic'])
    elif violation['check'] in ('publisher_exists', 'topic_published'):
        start = dataflow.topic(violation['topic'])
    elif violation['check'] == 'qos_compatible':
        start = dataflow.node(violation['subscriber'])
    else:
        start = dataflow.node(violation['node'])
    path = dataflow.find_path(links, start, _output(other), healthy)
    # A static frame is sent once, whatever its publisher receives. It only needs that publisher.
    if path and other.get('static') and (
            violation['check'] not in ('node_running', 'publisher_exists')
            or any(kind == 'topic' for kind, _ in path)):
        return None
    return path


def _route(path):
    """Return the way in words. It leaves out a frame at its end, so that frames can share it."""
    if path[-1][0] == 'frame':
        path = path[:-1]
    return ' -> '.join(name for kind, name in path if kind != 'publication')


def _why_unexplained(m, loops):
    for loop in loops:
        if m['id'] in loop:
            return (f'{", ".join(loop)} form a closed loop, so any of them may have caused the '
                    'others, and no failed check outside it explains them')
    if m['check'] == 'qos_compatible':
        if m['node']:
            return 'one side is not in the manifest, so its QoS may be intended'
        if m['intended']:
            return 'the node on the wrong side was not discovered'
        if None in (m['publisher'], m['subscriber']):
            return 'the node on one side was not discovered'
        return ('nothing says which side is wrong, and another fault that was found on this topic '
                'may be why the two meet there')
    if m['check'] == 'topic_published':
        return m['doubt']
    if m['check'] in ('publisher_exists', 'subscriber_exists'):
        return (f'{m["node"]} is not known to be absent, and no other topic fits as one that it '
                'uses by mistake')
    if m['check'] == 'frame_parent':
        return ('no known fault gives a frame another parent, and a transform does not say which '
                'node sent it')
    if not m['node']:
        return f'{m["topic"]} does not have exactly one known publisher, so nobody can be blamed'
    if m['check'] in FRAME_CHECKS and not m['has_publisher']:
        return f'{m["node"]} has no publisher on {m["topic"]}, and nothing shows why'
    return f'{m["node"]} is running, and no known fault makes it leave out a static frame'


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


def _orphans(failed):
    """Suspect a node for each topic that has subscribers but no publisher."""
    gone = {}
    for m in _of('topic_published', failed):
        blamed = m['blamed']
        if not blamed:
            continue
        node, topic = blamed['location'], blamed['topic']
        if blamed['fault_type'] == 'wrong_remap':
            yield _cause('wrong_remap', node, topic, [m],
                         f'{_name_advice(node)}. Instead, {" or ".join(blamed["others"])} may be '
                         'the one with the wrong name'), []
        elif node:
            # One node that left can have published several topics.
            gone.setdefault(node, []).append(m)
        else:
            yield _cause('dead_node', None, topic, [m], (
                f'check whether the node that should publish {topic} is running; if '
                f'{" and ".join(n or "the subscriber" for n in m["subscribers"])} can do without '
                'it, this is no fault')), []
    for node, evidence in gone.items():
        yield _cause('dead_node', node, None, evidence,
                     f'check why {node} left; it may have been stopped on purpose'), []


def _name_advice(node):
    return (f'find where {node} gets the wrong name; it could be a remap or the code, '
            "and this evidence can't tell which")


def _qos_mismatches(failed):
    failed = _of('qos_compatible', failed)
    proven = {}
    undecided = {}
    for m in failed:
        if m['proves'] and m['node']:
            proven.setdefault((m['node'], m['topic']), []).append(m)
        elif m['proves']:
            undecided.setdefault((m['publisher'], m['subscriber'], m['topic']), []).append(m)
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
    blamed = {(m['publisher'], m['subscriber'], m['topic'])
              for evidence in proven.values() for m in evidence}
    for (publisher, subscriber, topic), evidence in undecided.items():
        # Naming both sides would only repeat a fault of a pair whose wrong side is known.
        if (publisher, subscriber, topic) in blamed:
            continue
        settings = ' and '.join(dict.fromkeys(m['setting'] or 'QoS' for m in evidence))
        yield _cause('qos_mismatch', evidence[0]['proves']['location'], topic, evidence,
                     f'make the {settings} of {publisher} and {subscriber} on {topic} compatible; '
                     'nothing says which of them is wrong'), []


def _unresponsive_nodes(failed):
    by_node = {}
    for m in _outputs(failed):
        if m['unresponsive']:
            by_node.setdefault(m['node'], []).append(m)
    for node, evidence in by_node.items():
        advice = (f'check whether {node} is stuck, for example in a callback; a node that is only '
                  'busy, or never spins, does not answer either')
        yield _cause('dead_node', node, None, evidence, advice), []


def _slow_nodes(failed):
    """
    Blame a node once for everything that it sends too rarely, if that includes a topic.

    An overloaded node looks the same as one with several wrong settings. A node that fails only
    one check, or only sends stale frames, is left to the rules after this one.
    """
    by_node = {}
    for m in _outputs(failed):
        if m['node'] and _sent_too_rarely(m):
            by_node.setdefault(m['node'], []).append(m)
    for node, evidence in by_node.items():
        topics = [m['topic'] for m in _of('min_rate', evidence)]
        if not topics or len(evidence) == 1:
            continue
        names = ', '.join(m['frame'] if m['check'] in FRAME_CHECKS else m['topic']
                          for m in evidence)
        advice = (f'check first whether {node} is overloaded, then the rate that it is set to '
                  f'publish each of these at: {names}')
        topic = topics[0] if len(topics) == 1 else None
        yield _cause('slow_publisher', node, topic, evidence, advice), []


def _sent_too_rarely(m):
    """Whether a failed output is still sent, and its rate is what is wrong with it."""
    if m['silent']:
        return False
    return m['check'] == 'min_rate' or (m['has_publisher'] and not m['old_when_sent'])


def _stale_frames(failed):
    for m in _outputs(failed):
        if m['check'] not in FRAME_CHECKS or m['static'] or not m['has_publisher']:
            continue
        node = m['node']
        # The advice names no frame, so that frames can share it.
        if m['old_when_sent']:
            advice = (f'check which time {node} stamps its transforms with, and whether its input '
                      'is already old')
        elif m['silent']:
            advice = (f'check why {node} sends no such transform; it may lack the input that it '
                      'makes them from')
        else:
            advice = (f'check how often {node} is set to publish its transforms, and whether it '
                      'is overloaded')
        yield _cause('stale_tf', node, None, [m], advice, frame=m['frame']), []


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


def _cause(fault_type, location, topic, evidence, advice=None, *, frame=None):
    return {
        **fault(fault_type, location, topic, frame),
        'advice': advice,
        'evidence': [m['id'] for m in evidence],
    }


def _of(check, failed):
    return [m for m in failed if m['check'] == check]


def _outputs(measurements):
    """Return the checks of what nodes publish."""
    return [m for m in measurements if m['check'] in ('min_rate', *FRAME_CHECKS)]


def _missing_endpoints(failed):
    return _of('publisher_exists', failed) + _of('subscriber_exists', failed)


def outcome(causes, unexplained, measurements, unobserved=False):
    if causes:
        return 'partly diagnosed' if unexplained else 'diagnosed'
    if unexplained:
        return "I don't know"
    if unobserved or any(m['status'] == 'not_run' for m in measurements):
        return 'no fault found, but checks incomplete'
    return 'no fault found'


def label(cause, measurements):
    """Return 'confirmed' only if every check in the evidence proves its fault by itself."""
    proven = {m['id'] for m in measurements if m['proves']}
    return 'confirmed' if proven.issuperset(cause['evidence']) else 'suspected'


def label_claim(claim, evidence, measurements, links):
    """
    Label a fault that was not found by the rules, by the same standard as theirs.

    `claim` is a fault, and `evidence` holds the IDs that are cited for it.
    """
    cited = [m for m in measurements if m['id'] in evidence]
    if claim['fault_type'] == 'slow_publisher' and not claim['topic']:
        # Several outputs of one node, each of which must prove that the node is slow.
        proofs = [m for m in _outputs(cited)
                  if m['status'] == 'failed' and m['node'] == claim['location']]
        proven = (all(m['proves'] and _sent_too_rarely(m) for m in proofs)
                  and any(m['check'] == 'min_rate' for m in proofs))
    else:
        proofs = [m for m in cited if m['proves'] == claim]
        proven = bool(proofs)
    failed = [m for m in measurements if m['status'] == 'failed']
    doubted = _may_have_a_cause(
        [m['id'] for m in proofs], _disturbed(failed, links, frozenset()),
        _disturbed(failed, links, _healthy(measurements)))
    return 'confirmed' if proven and not doubted else 'suspected'
