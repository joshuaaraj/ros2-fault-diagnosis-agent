"""Compares the LLM's answer with the rules' answer that it reviewed."""
from fault_diagnosis.rules import possible_topics


def compare(rules_answer, claims, measurements):
    """
    Return what of the rules' answer the LLM accepted, and what it rejected.

    `claims` are the LLM's causes. The first result is a list with the rules' causes that are the
    same fault, for each claim. The second holds a rejection for each cause of the rules that
    doesn't fully stand: the `cause`, whether that `cause_kept` is one of the LLM's too, the
    `violations` that it doesn't explain according to the LLM, and why the rules had `dismissed`
    some of those as symptoms. Symptoms of something unexplained have no `cause`.
    """
    by_id = {m['id']: m for m in measurements}
    ours = rules_answer['root_causes']
    matches = [[c for c in ours if _same_fault(c, claim, by_id)] for claim in claims]
    # The violations that both answers put down to the same cause.
    agreed = {i for found, claim in zip(matches, claims) for cause in found
              for i in _explained(cause) if i in claim['explains']}
    rejected = []
    for cause in ours:
        kept = any(match is cause for found in matches for match in found)
        violations = [i for i in _explained(cause) if not kept or i not in agreed]
        if violations:
            rejected.append(_rejection(cause, kept, violations, rules_answer))
    symptoms = _made_causes(rules_answer, claims)
    if symptoms:
        rejected.append(_rejection(None, False, symptoms, rules_answer))
    return matches, rejected


def _rejection(cause, kept, violations, rules_answer):
    return {
        'cause': cause,
        'cause_kept': kept,
        'violations': violations,
        'dismissed': [d for d in rules_answer['dismissed_symptoms']
                      if d['measurement'] in violations],
    }


def _made_causes(rules_answer, claims):
    """Return the symptoms of something unexplained that the LLM explains without that."""
    explained = {i for cause in rules_answer['root_causes'] for i in _explained(cause)}
    unexplained = set(rules_answer['unexplained_violations'])
    found = []
    for i in (d['measurement'] for d in rules_answer['dismissed_symptoms']):
        explaining = [claim for claim in claims if i in claim['explains']]
        if i not in explained and explaining and not any(
                unexplained.intersection(claim['explains']) for claim in explaining):
            found.append(i)
    return found


def _explained(cause):
    return list(dict.fromkeys(cause['evidence'] + cause['should_recover']))


def _same_fault(ours, claim, by_id):
    """Whether the LLM blames what the rules blame, although the two can word it differently."""
    if ours['fault_type'] != claim['fault_type']:
        return False
    if ours['frame'] != claim['frame']:
        # The rules have a cause for each frame of a node, and the LLM one for all of them.
        return (ours['location'] == claim['location']
                and not set(ours['evidence']).isdisjoint(claim['explains']))
    possible = possible_topics(ours, by_id)
    if (ours['location'], ours['topic']) == (claim['location'], claim['topic']) and not possible:
        return True
    # One of them is less specific, so they must also be about the same violations.
    if not set(_explained(ours)).intersection(claim['explains']):
        return False
    # The rules name both sides of a pair if nothing says which is wrong. The LLM names one.
    if isinstance(ours['location'], list):
        return claim['location'] in ours['location'] and claim['topic'] == ours['topic']
    if ours['location'] != claim['location']:
        return False
    if ours['fault_type'] == 'slow_publisher':
        # Without a topic, a slow publisher has several.
        return claim['topic'] is None or ours['topic'] is None and claim['topic'] in {
            by_id[i]['topic'] for i in ours['evidence'] if by_id[i]['check'] == 'min_rate'}
    return claim['topic'] in possible
