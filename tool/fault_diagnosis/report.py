"""Builds report.json, and renders the printed report from nothing else."""
from fault_diagnosis.checks import fault, measure
from fault_diagnosis.dataflow import ROS_TOPICS, TF_TOPICS, find_links
from fault_diagnosis.expectations import expect
from fault_diagnosis.files import new_id
from fault_diagnosis.frames import alike, describe
from fault_diagnosis.blind_spots import (
    NAMELESS, NOTHING_RECEIVED, nothing_received, why_unheard)
from fault_diagnosis.investigation import (
    CALL_LIMIT, INVALID_ANSWER, MAX_CALLS, MAX_S, MAX_TURNS, NO_TOOL_CALL, TIME_LIMIT, TURN_LIMIT,
    investigate)
from fault_diagnosis.llm import CONTEXT_LIMIT, CONTEXT_TOKENS, OUTPUT_LIMIT, REFUSAL
from fault_diagnosis.manifest import parse_manifest
from fault_diagnosis.observations import observe
from fault_diagnosis.rates import measure_rates
from fault_diagnosis.recording import parse_recording
from fault_diagnosis.review import compare
from fault_diagnosis.rules import (
    FRAME_CHECKS, apply_rules, label_claim, outcome, possible_topics, settled_by)

SCHEMA_VERSION = 1

RULES_ONLY = 'rules-only'
LLM_ONLY = 'LLM-only'
HYBRID = 'hybrid'

FAULTS = {
    'dead_node': '{location} is a dead node',
    'qos_mismatch': '{location} has a QoS mismatch on {topic}',
    'slow_publisher': '{location} is a slow publisher on {topic}',
    'stale_tf': '{location} has stale TF for {frame}',
    'wrong_remap': '{location} has a wrong remap of {topic}',
}
SOURCES = {'rules': 'the rules', 'llm': 'the LLM'}
# A server error or a spending cap is printed as it is instead.
WHY_NO_ANSWER = {
    TURN_LIMIT: f'the LLM submitted no diagnosis within {MAX_TURNS} turns',
    CALL_LIMIT: f'the LLM submitted no diagnosis within {MAX_CALLS} tool calls',
    TIME_LIMIT: f'the LLM submitted no diagnosis within {MAX_S // 60} minutes',
    OUTPUT_LIMIT: 'a reply of the LLM was cut off after {max_output_tokens} tokens',
    CONTEXT_LIMIT: 'the conversation with the LLM filled its context of '
                   f'{CONTEXT_TOKENS} tokens',
    REFUSAL: 'the LLM refused to go on',
    NO_TOOL_CALL: 'the LLM replied twice without calling a tool',
    INVALID_ANSWER: 'the LLM twice submitted an invalid diagnosis',
}
WHY_FALLBACK = {
    **WHY_NO_ANSWER,
    TURN_LIMIT: f'the LLM hit its {MAX_TURNS}-turn limit',
    CALL_LIMIT: f'the LLM hit its limit of {MAX_CALLS} tool calls',
    TIME_LIMIT: f'the LLM hit its {MAX_S // 60}-minute limit',
}

# What to call the checks that could not be run.
KINDS = {
    'node_running': 'nodes',
    'publisher_exists': 'publishers',
    'subscriber_exists': 'subscribers',
    'topic_published': 'publishers',
    'qos_compatible': 'QoS',
    'min_rate': 'rates',
    'frame_arrives': 'frames',
    'max_age': 'frame ages',
}
SHARE_IPC = (
    "What to do: let this tool share the system's IPC namespace, as Fast DDS sends messages "
    'through shared memory on one machine. For a system in Docker, start its container with '
    '--ipc shareable and this tool with --ipc container:<name>.')
# A hung node can be why nothing was received, but not answering doesn't prove that it hung.
UNANSWERED = (
    'Visible, but did not answer a parameter call: {nodes}. This is not a fault by itself: a node '
    'may have hung, be busy or never spin, or the call may have been lost like the messages.')


def build_report(recording_file, manifest_file=None, variant=RULES_ONLY, llm=None,
                 on_ask=lambda: None):
    """
    Diagnose a recording with the rules, an LLM, or an LLM that reviews the rules' answer.

    Both files are InputFiles, and the manifest is optional. `on_ask` is called before the LLM is
    asked. Return the report, and the conversation with the LLM or None.
    """
    manifest = parse_manifest(manifest_file) if manifest_file else None
    recording = parse_recording(recording_file)
    manifest = manifest or expect(recording)
    links = find_links(recording, manifest)
    measurements = measure(recording, manifest, links)
    rates = measure_rates(recording)
    # What was seen without a manifest to compare it with. None of it is a violation.
    observations = [] if manifest['given'] else observe(recording, rates, measurements)
    # Without a manifest, there may be no check that shows how little could be observed.
    unobserved = not manifest['given'] and bool(
        not recording['nodes'] or why_unheard(recording))
    rules_answer = found = None
    rejected = []
    if variant != LLM_ONLY:
        rules_answer = apply_rules(measurements, links, unobserved)
    if variant == LLM_ONLY or (
            variant == HYBRID and any(m['status'] == 'failed' for m in measurements)):
        on_ask()
        found = investigate(llm, recording, manifest, measurements, observations, rules_answer)
    if found and (found['submission'] or variant == LLM_ONLY):
        answer = _llm_answer(found['submission'], measurements, links, unobserved)
        if rules_answer:
            rejected = _attribute(answer['root_causes'], rules_answer, measurements)
    else:
        answer = _rules_answer(rules_answer, found and _why(WHY_FALLBACK, found['llm']))
    report = {
        'schema_version': SCHEMA_VERSION,
        'report_id': new_id(),
        'variant': variant,
        'recording': recording_file.identity,
        'manifest': manifest_file.identity if manifest_file else None,
        'answer': answer,
        # Null if the rules were not asked.
        'rules_answer': rules_answer,
        # What the LLM changed in the rules' answer, if it reviewed that.
        'rejected': rejected,
        'measurements': measurements,
        # Every topic's rate, also of those without a minimum.
        'rates': list(rates.values()),
        'observations': observations,
        'notes': _notes(recording, manifest),
        # What the LLM looked up in the recording.
        'evidence': found['evidence'] if found else [],
        'llm': found['llm'] if found else None,
    }
    return report, found and found['transcript']


def _rules_answer(rules_answer, fallback_reason):
    return {
        'outcome': rules_answer['outcome'],
        'root_causes': [{**c, 'blamed_by': ['rules']} for c in rules_answer['root_causes']],
        'unexplained_violations': rules_answer['unexplained_violations'],
        'source': 'rules',
        'fallback_reason': fallback_reason,
    }


def _why(reasons, llm):
    reason = reasons.get(llm['stopped_because'])
    return reason.format(**llm) if reason else _clean(llm['error'])


def _attribute(causes, rules_answer, measurements):
    """Mark, in the LLM's causes, those that the rules blamed too. Return what it rejected."""
    matches, rejected = compare(rules_answer, causes, measurements)
    for cause, found in zip(causes, matches):
        if found:
            cause['blamed_by'] = ['rules', 'llm']
            # Advice for a pair would still leave open which side is wrong.
            advice = [c['advice'] for c in found
                      if c['advice'] and c['location'] == cause['location']]
            cause['advice'] = '; '.join(dict.fromkeys(advice)) or None
    return rejected


def _llm_answer(submission, measurements, links, unobserved):
    """Turn a submission into an answer. The labels come from the checks, never from the LLM."""
    if submission is None:
        outcome_, causes, unexplained = 'no answer', [], []
    else:
        unexplained = submission['unexplained']
        causes = [_claimed_cause(c, measurements, links) for c in submission['root_causes']]
        outcome_ = outcome(causes, unexplained, measurements, unobserved)
    return {
        'outcome': outcome_,
        'root_causes': causes,
        'unexplained_violations': unexplained,
        'unexplained_reason': submission and submission['unexplained_reason'],
        'source': 'llm',
        'fallback_reason': None,
    }


def _claimed_cause(cause, measurements, links):
    claim = fault(cause['fault_type'], cause['node'], cause['topic'], cause['frame'])
    cited = {*cause['evidence'], *cause['explains']}
    return {
        **claim,
        'advice': None,
        'evidence': cause['evidence'],
        'label': label_claim(claim, cited, measurements, links),
        # The missing manifest entries that would show whether this is the cause.
        'settled_by': settled_by(cited, measurements),
        'explains': cause['explains'],
        'should_recover': [i for i in cause['explains'] if i not in cause['evidence']],
        'reason': cause['reason'],
        'blamed_by': ['llm'],
    }


def _notes(recording, manifest):
    """What is worth knowing but is never a fault."""
    known_topics = ROS_TOPICS | set(manifest['topics'])
    if manifest['frames']:
        known_topics.update(TF_TOPICS)
    return {
        'no_nodes_seen': not recording['nodes'],
        'no_messages_received': nothing_received(recording),
        # A node that couldn't be asked is not among them.
        'unanswered_nodes': sorted(
            node for node, answered in recording['responding'].items() if answered is False),
        # Without a manifest, there is no list for anything to be missing from.
        'unlisted_nodes': sorted(
            set(recording['nodes']) - set(manifest['nodes'])) if manifest['given'] else [],
        'unlisted_topics': sorted(
            {e['topic'] for e in recording['endpoints']} - known_topics
            ) if manifest['given'] else [],
        'type_differences': _type_differences(recording, manifest),
    }


def _type_differences(recording, manifest):
    found = {}
    for e in recording['endpoints']:
        expected = manifest['topics'].get(e['topic'], {}).get('type')
        if expected and e['type'] != expected:
            found.setdefault((e['topic'], expected, e['type']), set()).add(
                e['node'] or 'an undiscovered node')
    return [{'topic': topic, 'expected': expected, 'found': type_, 'nodes': sorted(nodes)}
            for (topic, expected, type_), nodes in sorted(found.items())]


def render(report):
    """Return the printed report."""
    answer = report['answer']
    notes = report['notes']
    measurements = {m['id']: m for m in report['measurements']}
    causes = answer['root_causes']
    by_llm = answer['source'] == 'llm'

    given = report['manifest'] is not None
    not_run = [m for m in report['measurements'] if m['status'] == 'not_run']
    # Silence doesn't matter if it kept no check from being run.
    deaf = notes['no_messages_received'] and (not given or any(
        m['problem'] in (NOTHING_RECEIVED, NAMELESS) for m in not_run))
    violated = causes or answer['unexplained_violations']

    sections = [["Couldn't check the system: no messages received." if deaf and not violated
                 and answer['outcome'] != 'no answer'
                 else _llm_verdict(report) if by_llm
                 else _verdict(answer, measurements),
                 *_sources(report)]]
    sections[0] += [f'What to do: {advice}.'
                    for advice in dict.fromkeys(cause['advice'] for cause in causes) if advice]
    if deaf and (violated or answer['outcome'] == 'no answer'):
        sections[0].append("Couldn't check everything: no messages received.")
    if deaf:
        sections[0].append(SHARE_IPC)
        if notes['unanswered_nodes']:
            sections[0].append(UNANSWERED.format(nodes=', '.join(notes['unanswered_nodes'])))
    sections += (_llm_sections if by_llm else _rules_sections)(report, measurements)
    if not_run:
        sections.append(['Not checked', *_not_checked(not_run)])
    if report['observations']:
        sections.append(['Observed, and not a fault by itself']
                        + [f'  {o["text"]}' for o in report['observations']])

    lines = []
    if notes['no_nodes_seen'] and not notes['no_messages_received']:
        lines.append("No node was visible at all. Check that the tool shares the system's "
                     'network and ROS_DOMAIN_ID.')
    for kind in ('nodes', 'topics'):
        if notes[f'unlisted_{kind}']:
            lines.append(f'Not in the manifest, and not a fault: {kind} '
                         + ', '.join(notes[f'unlisted_{kind}']))
    lines += [f'Type differs from the manifest, and not a fault: {d["topic"]} is {d["found"]}, '
              f'not {d["expected"]}, at {", ".join(d["nodes"])}'
              for d in notes['type_differences']]
    if lines:
        sections.append(lines)

    statuses = [m['status'] for m in report['measurements']]
    counts = f'Checks: {statuses.count("failed")} failed, {statuses.count("passed")} passed'
    if not_run:
        counts += f', {len(not_run)} not run'
    sections.append([counts])
    return '\n\n'.join('\n'.join(section) for section in sections) + '\n'


def _sources(report):
    """Return the lines that say who gave the answer, or blamed each cause."""
    answer = report['answer']
    causes, source = answer['root_causes'], SOURCES[answer['source']]
    if answer['outcome'] == 'no answer':
        return [f'Asked: {source}']
    done = 'Blamed' if causes else 'Answered'
    if answer['fallback_reason']:
        return [f'{done} by the rules only; {answer["fallback_reason"]}']
    if report['variant'] != HYBRID:
        return [f'{done} by: {source}']
    if report['llm'] is None:
        return [f'{done} by: {source}; the LLM was not asked, as there is no violation']
    groups = {}
    for cause in causes:
        groups.setdefault(tuple(cause['blamed_by']), []).append(_llm_fault(cause))
    lines = []
    for blamed_by, faults in groups.items():
        who = ' and '.join(SOURCES[s] for s in blamed_by) + (
            ' only' if len(blamed_by) == 1 else '')
        lines.append(f'Blamed by: {who}' + (f' ({", ".join(faults)})' if len(groups) > 1 else ''))
    if not causes:
        lines.append(f'{done} by: {source}')
    if not report['rules_answer']['root_causes']:
        lines.append('The rules named no cause.')
    return lines


def _rejected(report, measurements):
    """Return what the rules concluded and the LLM didn't."""
    lines = []
    for r in report['rejected']:
        cause, violations = r['cause'], r['violations']
        fault_ = cause and _fault(cause, measurements)
        if not cause:
            some = 'is a symptom' if len(violations) == 1 else 'are symptoms'
            lines.append(f'  {", ".join(violations)} {some} of what is unexplained')
        elif r['cause_kept']:
            lines.append(f'  {fault_}: accepted, but not as the cause of {", ".join(violations)}')
        else:
            recover = cause['should_recover']
            lines += [f'  {fault_}', f'     evidence: {", ".join(cause["evidence"])}'
                      + (f'; should recover: {", ".join(recover)}' if recover else '')]
        lines += [f'     {d["measurement"]}: {d["reason"]}' for d in r['dismissed']]
    return [["The rules' reasoning, rejected by the LLM", *lines]] if lines else []


def _rules_sections(report, measurements):
    """Return what the rules' answer rests on, and what they leave unexplained."""
    answer, given = report['answer'], report['manifest'] is not None
    causes = answer['root_causes']
    sections = []
    if causes:
        evidence = [measurements[i] for cause in causes for i in cause['evidence']]
        sections.append(['Evidence'] + [
            line for m, _ in _share_lines(evidence) for line in _measurement(m, given)])
    # Two causes can share a symptom.
    recovering = dict.fromkeys(i for cause in causes for i in cause['should_recover'])
    if recovering:
        fixed = 'this is' if len(_faults(causes, measurements)) == 1 else 'these are'
        sections.append([f'Should recover once {fixed} fixed']
                        + [_finding(m) for m, _ in _share_lines(
                            measurements[i] for i in recovering)])
    if answer['unexplained_violations']:
        reasons = {u['measurement']: u['reason']
                   for u in report['rules_answer']['unexplained_reasons']}
        unexplained = [measurements[i] for i in answer['unexplained_violations']]
        sections.append(['Unexplained'] + [
            line for m, why in _share_lines(unexplained, reasons)
            for line in (*_measurement(m, given), *([f'     why: {why}'] if why else []))])
        symptoms = [d for d in report['rules_answer']['dismissed_symptoms']
                    if d['measurement'] not in recovering]
        if symptoms:
            sections.append(['Symptoms of the unexplained'] + [
                line for m, why in _share_lines(
                    [measurements[d['measurement']] for d in symptoms],
                    {d['measurement']: d['reason'] for d in symptoms})
                for line in (_finding(m), f'     {why}')])
    if report['llm']:
        sections.append(_llm_use(report['llm']))
    return sections


def _llm_sections(report, measurements):
    """Return what was measured, what the LLM looked up, and what it made of both."""
    answer, given = report['answer'], report['manifest'] is not None
    causes, unexplained = answer['root_causes'], answer['unexplained_violations']
    violated = {*unexplained, *(i for cause in causes for i in cause['explains'])}
    cited = violated.union(*(cause['evidence'] for cause in causes))
    sections = []
    for title, found in (
            ('Measured', [m for i, m in measurements.items() if i in cited]),
            ('Measured, but not mentioned by the LLM', [
                m for i, m in measurements.items() if m['status'] == 'failed' and i not in cited])):
        if found:
            sections.append([title] + [
                line for m, _ in _share_lines(found) for line in _measurement(m, given)])
    if report['evidence']:
        sections.append(['Looked up by the LLM in the same recording'] + [
            f'  {e["id"]}: {e["summary"]}' for e in report['evidence']])
    elif answer['outcome'] == "I don't know":
        sections.append(['Looked up by the LLM in the same recording', '  nothing'])
    reasoning = []
    for cause in causes:
        reasoning += [
            f'  {_llm_fault(cause)}: {_quote(cause["reason"])}',
            f'     explains: {", ".join(cause["explains"])}; '
            f'evidence: {", ".join(cause["evidence"])}']
    if unexplained:
        reasoning.append(f'  {", ".join(unexplained)} unexplained: '
                         f'{_quote(answer["unexplained_reason"])}')
    if reasoning:
        sections.append(["The LLM's reasoning, not checked", *reasoning])
    return [*sections, *_rejected(report, measurements), _llm_use(report['llm'])]


def _llm_use(llm):
    cost = '' if llm['dollars'] is None else f', cost: ${llm["dollars"]:.4f}'
    if llm['dollars_at_risk']:
        cost += f' to ${llm["dollars"] + llm["dollars_at_risk"]:.4f}'
    return [f'LLM: {llm["model"]}, turns: {llm["turns"]}, tool calls: {llm["tool_calls"]}, '
            f'tokens: {llm["tokens"]}, time: {llm["time_s"]:.0f} s{cost}']


def _quote(text):
    return f'"{_clean(text)}"'


def _clean(text):
    """Put foreign text on one line, without characters that could control a terminal."""
    return ''.join(c for c in ' '.join(text.split()) if c.isprintable())


def _llm_verdict(report):
    answer, llm = report['answer'], report['llm']
    outcome_ = answer['outcome'][0].upper() + answer['outcome'][1:]
    if answer['outcome'] == 'no answer':
        return f'{outcome_}: {_why(WHY_NO_ANSWER, llm)}.'
    if answer['root_causes']:
        return f'{outcome_}: {", ".join(_llm_fault(cause) for cause in answer["root_causes"])}.'
    return f'{outcome_}.'


def _llm_fault(cause):
    if cause['location'] is None:
        fault_ = _unknown_dead_node(cause)
    elif cause['topic'] or cause['frame'] or cause['fault_type'] == 'dead_node':
        fault_ = FAULTS[cause['fault_type']].format(**cause)
    elif cause['fault_type'] == 'wrong_remap':
        fault_ = f'{cause["location"]} is running under a wrong name'
    else:
        fault_ = f'{cause["location"]} is a slow publisher'
    return fault_ + (' (suspected)' if cause['label'] == 'suspected' else '')


def _verdict(answer, measurements):
    outcome = answer['outcome']
    outcome = outcome[0].upper() + outcome[1:]
    causes = ', '.join(_faults(answer['root_causes'], measurements))
    if causes:
        return f'{outcome}: {causes}.'
    if answer['unexplained_violations']:
        return f'{outcome}: checks failed, but no known fault explains them.'
    return f'{outcome}.'


def _fault(cause, measurements):
    first = measurements[cause['evidence'][0]]
    if first['check'] == 'node_running' and cause['fault_type'] == 'wrong_remap':
        fault = f'{cause["location"]} is running under a wrong name'
    elif cause['fault_type'] == 'slow_publisher':
        # One slow node can be blamed for several topics, and for frames as well.
        evidence = [measurements[i] for i in cause['evidence']]
        topics = ' and '.join(m['topic'] for m in evidence if 'frame' not in m)
        frames = ', '.join(m['frame'] for m in evidence if 'frame' in m)
        fault = FAULTS['slow_publisher'].format(location=cause['location'], topic=topics)
        if frames:
            fault += f' with stale TF for {frames}'
    elif cause['fault_type'] == 'wrong_remap' and not cause['topic']:
        fault = FAULTS['wrong_remap'].format(
            location=cause['location'], topic=' or '.join(possible_topics(cause, measurements)))
    elif cause['location'] is None:
        fault = _unknown_dead_node(cause)
    elif isinstance(cause['location'], list):
        fault = f'{" and ".join(cause["location"])} have a QoS mismatch on {cause["topic"]}'
    else:
        fault = FAULTS[cause['fault_type']].format(**cause)
    return fault + (' (suspected)' if cause['label'] == 'suspected' else '')


def _unknown_dead_node(cause):
    return FAULTS['dead_node'].format(
        location=f'the unknown node that should publish {cause["topic"]}')


def _faults(causes, measurements):
    """Name each fault, but the stale frames of one node together."""
    groups = {}
    for cause in causes:
        key = (cause['fault_type'], str(cause['location']), cause['topic'], cause['label'],
               # What to print instead of a topic, if it isn't clear which one.
               str(measurements[cause['evidence'][0]].get('fits')))
        groups.setdefault(key, []).append(cause)
    return [_fault({**shared[0], 'frame': ', '.join(c['frame'] or '' for c in shared)},
                   measurements)
            for shared in groups.values()]


def _share_lines(found, reasons=None):
    """
    Return the measurements to print, each with its reason, if there is one.

    Frames from one publisher that fail in the same way, for the same reason, become one.
    """
    groups = {}
    for m in found:
        why = (reasons or {}).get(m['id'])
        key = (*alike(m), why) if m['check'] in FRAME_CHECKS else m['id']
        groups.setdefault(key, (why, []))[1].append(m)
    return [
        (group[0] if len(group) == 1 else
         {**group[0], **describe(group), 'id': ', '.join(m['id'] for m in group)}, why)
        for why, group in groups.values()]


def _not_checked(not_run):
    """Return the lines for the checks that could not be run, with each reason only once."""
    groups = {}
    for m in not_run:
        groups.setdefault(m['problem'] or m['id'], []).append(m)
    lines = []
    for problem, group in groups.items():
        shared = _share_lines(group)
        if len(shared) == 1:
            ((m, _),) = shared
            lines.append(f'  {m["id"]}: {m["reason"]}')
            continue
        lines.append(f'  {problem}:')
        for check, kind in KINDS.items():
            found = [f'{m["id"]} {_subject(m)}' for m in group if m['check'] == check]
            if found:
                lines.append(f'     {kind}: {", ".join(found)}')
    return lines


def _subject(m):
    """Say what a check is about, with the rate if one was measured."""
    if m['check'] == 'qos_compatible':
        pair = ' and '.join(m[side] or f'an undiscovered {side}'
                            for side in ('publisher', 'subscriber'))
        return f'{pair} on {m["topic"]}'
    if m['check'] == 'min_rate':
        return m['topic'] + ('' if m['value'] == 'unknown' else f' ({m["value"]})')
    if m['check'] in FRAME_CHECKS:
        return m['frame']
    return m['node'] + (f' on {m["topic"]}' if m['topic'] else '')


def _finding(measurement):
    # Only a violation has a label, but an LLM can cite other measurements too.
    label = measurement['label'] or measurement['status'].replace('_', ' ')
    return f'  {measurement["id"]} ({label}): {measurement["reason"]}'


def _measurement(measurement, given):
    entry, missing = measurement['manifest_entry'], measurement.get('settled_by')
    failed = measurement['status'] == 'failed'
    if not given and failed:
        entry = 'none given' + (f'; {" and ".join(missing)} would settle this' if missing else '')
    lines = [_finding(measurement),
             f'     measured: {measurement["value"]}, expected: {measurement["limit"]}']
    if entry or failed:
        lines.append(f'     manifest: {entry or "does not say which side is wrong"}')
    return lines
