"""Compares the LLM's answer with the rules' answer that it reviewed."""


def compare(rules_answer, causes, measurements):
    """
    Return who blamed each of the LLM's `causes`, and what it rejected of the rules' answer.

    The first is a list with the matching cause of the rules, or None, for each of `causes`.
    Each rejection holds the rules' `cause`, whether that `cause_kept` is one of the LLM's too, the
    `violations` that it doesn't explain according to the LLM, and why the rules had `dismissed`
    some of those as symptoms.
    """
    by_id = {m['id']: m for m in measurements}
    ours = rules_answer['root_causes']
    matches = [next((c for c in ours if _same_fault(c, claimed, by_id)), None)
               for claimed in causes]
    # The violations that both answers put down to the same cause.
    agreed = {i for match, claimed in zip(matches, causes) if match
              for i in _explained(match) if i in claimed['explains']}
    rejected = []
    for cause in ours:
        kept = any(match is cause for match in matches)
        violations = [i for i in _explained(cause) if not kept or i not in agreed]
        if violations:
            rejected.append({
                'cause': cause,
                'cause_kept': kept,
                'violations': violations,
                'dismissed': [d for d in rules_answer['dismissed_symptoms']
                              if d['measurement'] in violations],
            })
    return matches, rejected


def _explained(cause):
    return dict.fromkeys(cause['evidence'] + cause['should_recover'])


def _same_fault(ours, claimed, by_id):
    """Whether the LLM blames what the rules blame, although it has fewer ways to say so."""
    if ours['fault_type'] != claimed['fault_type'] or ours['frame'] != claimed['frame']:
        return False
    # The rules name both sides of a pair if nothing says which is wrong. The LLM names one.
    sides = ours['location'] if isinstance(ours['location'], list) else [ours['location']]
    if claimed['location'] not in sides:
        return False
    if ours['topic'] == claimed['topic']:
        return ours['topic'] is not None or not _fitting_topics(ours, by_id)
    if ours['fault_type'] == 'slow_publisher':
        # One slow node is one fault. Without a topic, it has several.
        return None in (ours['topic'], claimed['topic'])
    return ours['topic'] is None and claimed['topic'] in _fitting_topics(ours, by_id)


def _fitting_topics(cause, by_id):
    """Return the topics of which any may be the one in a wrong remap, if the rules can't tell."""
    if cause['fault_type'] != 'wrong_remap':
        return []
    return by_id[cause['evidence'][0]].get('fits', [])
