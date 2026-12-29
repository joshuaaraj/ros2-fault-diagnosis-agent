"""Builds report.json, and renders the printed report from nothing else."""
from fault_diagnosis.checks import measure
from fault_diagnosis.dataflow import ROS_TOPICS, TF_TOPICS, find_links
from fault_diagnosis.expectations import expect
from fault_diagnosis.files import new_id
from fault_diagnosis.frames import alike, describe
from fault_diagnosis.blind_spots import (
    NAMELESS, NOTHING_RECEIVED, nothing_received, why_unheard)
from fault_diagnosis.manifest import parse_manifest
from fault_diagnosis.observations import observe
from fault_diagnosis.rates import measure_rates
from fault_diagnosis.recording import parse_recording
from fault_diagnosis.rules import FRAME_CHECKS, apply_rules

SCHEMA_VERSION = 1

FAULTS = {
    'dead_node': '{location} is a dead node',
    'qos_mismatch': '{location} has a QoS mismatch on {topic}',
    'slow_publisher': '{location} is a slow publisher on {topic}',
    'stale_tf': '{location} has stale TF for {frame}',
    'wrong_remap': '{location} has a wrong remap of {topic}',
}
SOURCES = {'rules': 'the rules'}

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


def build_report(recording_file, manifest_file=None):
    """Diagnose a recording, with or without a manifest. Both arguments are InputFiles."""
    manifest = parse_manifest(manifest_file) if manifest_file else None
    recording = parse_recording(recording_file)
    manifest = manifest or expect(recording)
    links = find_links(recording, manifest)
    measurements = measure(recording, manifest, links)
    rates = measure_rates(recording)
    # Without a manifest, there may be no check that shows how little could be observed.
    unobserved = not manifest['given'] and bool(
        not recording['nodes'] or why_unheard(recording))
    rules_answer = apply_rules(measurements, links, unobserved)
    return {
        'schema_version': SCHEMA_VERSION,
        'report_id': new_id(),
        'variant': 'rules-only',
        'recording': recording_file.identity,
        'manifest': manifest_file.identity if manifest_file else None,
        'answer': {
            'outcome': rules_answer['outcome'],
            'root_causes': rules_answer['root_causes'],
            'unexplained_violations': rules_answer['unexplained_violations'],
            'source': 'rules',
            'fallback_reason': None,
        },
        'rules_answer': rules_answer,
        'measurements': measurements,
        # Every topic's rate, also of those without a minimum.
        'rates': list(rates.values()),
        # What was seen without a manifest to compare it with. None of it is a violation.
        'observations': [] if manifest['given'] else observe(
            recording, rates, measurements),
        'notes': _notes(recording, manifest),
        'evidence': [],
        'llm': None,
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
    source = SOURCES[answer['source']]

    given = report['manifest'] is not None
    not_run = [m for m in report['measurements'] if m['status'] == 'not_run']
    # Silence doesn't matter if it kept no check from being run.
    deaf = notes['no_messages_received'] and (not given or any(
        m['problem'] in (NOTHING_RECEIVED, NAMELESS) for m in not_run))
    violated = causes or answer['unexplained_violations']

    sections = [["Couldn't check the system: no messages received." if deaf and not violated
                 else _verdict(answer, measurements),
                 f'{"Blamed" if causes else "Answered"} by: {source}']]
    sections[0] += [f'What to do: {advice}.'
                    for advice in dict.fromkeys(cause['advice'] for cause in causes) if advice]
    if deaf and violated:
        sections[0].append("Couldn't check everything: no messages received.")
    if deaf:
        sections[0].append(SHARE_IPC)
        if notes['unanswered_nodes']:
            sections[0].append(UNANSWERED.format(nodes=', '.join(notes['unanswered_nodes'])))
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
            location=cause['location'], topic=' or '.join(first['fits']))
    elif cause['location'] is None:
        fault = FAULTS['dead_node'].format(
            location=f'the unknown node that should publish {cause["topic"]}')
    elif isinstance(cause['location'], list):
        fault = f'{" and ".join(cause["location"])} have a QoS mismatch on {cause["topic"]}'
    else:
        fault = FAULTS[cause['fault_type']].format(**cause)
    return fault + (' (suspected)' if cause['label'] == 'suspected' else '')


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
    return f'  {measurement["id"]} ({measurement["label"]}): {measurement["reason"]}'


def _measurement(measurement, given):
    entry, missing = measurement['manifest_entry'], measurement.get('settled_by')
    if not given:
        entry = 'none given' + (f'; {" and ".join(missing)} would settle this' if missing else '')
    return [
        _finding(measurement),
        f'     measured: {measurement["value"]}, expected: {measurement["limit"]}',
        f'     manifest: {entry or "does not say which side is wrong"}',
    ]
