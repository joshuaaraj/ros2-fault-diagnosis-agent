"""Builds report.json, and renders the printed report from nothing else."""
from fault_diagnosis.checks import TF_TOPICS, measure
from fault_diagnosis.dataflow import ROS_TOPICS, find_links
from fault_diagnosis.files import new_id
from fault_diagnosis.manifest import parse_manifest
from fault_diagnosis.rates import measure_rates
from fault_diagnosis.recording import parse_recording
from fault_diagnosis.rules import apply_rules

SCHEMA_VERSION = 1

FAULTS = {
    'dead_node': '{location} is a dead node',
    'qos_mismatch': '{location} has a QoS mismatch on {topic}',
    'slow_publisher': '{location} is a slow publisher on {topic}',
    'wrong_remap': '{location} has a wrong remap of {topic}',
}
SOURCES = {'rules': 'the rules'}


def build_report(recording_file, manifest_file):
    """Diagnose a recording. Both arguments are InputFiles."""
    manifest = parse_manifest(manifest_file)
    recording = parse_recording(recording_file)
    measurements = measure(recording, manifest)
    rules_answer = apply_rules(measurements, find_links(recording, manifest))
    return {
        'schema_version': SCHEMA_VERSION,
        'report_id': new_id(),
        'variant': 'rules-only',
        'recording': recording_file.identity,
        'manifest': manifest_file.identity,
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
        'rates': list(measure_rates(recording).values()),
        'notes': _notes(recording, manifest),
        'evidence': [],
        'llm': None,
    }


def _notes(recording, manifest):
    """What is worth knowing but is never a fault."""
    known_topics = ROS_TOPICS | set(manifest['topics'])
    if manifest['frames']:
        known_topics |= TF_TOPICS
    return {
        'no_nodes_seen': not recording['nodes'],
        'unlisted_nodes': sorted(set(recording['nodes']) - set(manifest['nodes'])),
        'unlisted_topics': sorted({e['topic'] for e in recording['endpoints']} - known_topics),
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
    measurements = {m['id']: m for m in report['measurements']}
    causes = answer['root_causes']
    source = SOURCES[answer['source']]

    sections = [[_verdict(answer), f'{"Blamed" if causes else "Answered"} by: {source}']]
    sections[0] += [f'What to do: {cause["advice"]}.' for cause in causes if cause['advice']]
    if causes:
        sections.append(['Evidence'] + [
            line for cause in causes for i in cause['evidence']
            for line in _measurement(measurements[i])])
    # Two causes can share a symptom.
    recovering = dict.fromkeys(i for cause in causes for i in cause['should_recover'])
    if recovering:
        fixed = 'this is' if len(causes) == 1 else 'these are'
        sections.append([f'Should recover once {fixed} fixed']
                        + [_finding(measurements[i]) for i in recovering])
    if answer['unexplained_violations']:
        sections.append(['Unexplained'] + [
            line for i in answer['unexplained_violations']
            for line in _measurement(measurements[i])])
        symptoms = [d for d in report['rules_answer']['dismissed_symptoms']
                    if d['measurement'] not in recovering]
        if symptoms:
            sections.append(['Symptoms of the unexplained'] + [
                line for d in symptoms
                for line in (_finding(measurements[d['measurement']]), f'     {d["reason"]}')])
    not_run = [m for m in report['measurements'] if m['status'] == 'not_run']
    if not_run:
        sections.append(['Not checked'] + [f'  {m["id"]}: {m["reason"]}' for m in not_run])

    notes = report['notes']
    lines = []
    if notes['no_nodes_seen']:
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
    if 'undetermined' in statuses:
        counts += f', {statuses.count("undetermined")} undetermined'
    if not_run:
        counts += f', {len(not_run)} not run'
    sections.append([counts])
    return '\n\n'.join('\n'.join(section) for section in sections) + '\n'


def _verdict(answer):
    outcome = answer['outcome']
    outcome = outcome[0].upper() + outcome[1:]
    causes = ', '.join(_fault(cause) for cause in answer['root_causes'])
    if causes:
        return f'{outcome}: {causes}.'
    if answer['unexplained_violations']:
        return f'{outcome}: checks failed, but no known fault explains them.'
    return f'{outcome}.'


def _fault(cause):
    if cause['fault_type'] == 'wrong_remap' and not cause['topic']:
        fault = f'{cause["location"]} is running under a wrong name'
    else:
        fault = FAULTS[cause['fault_type']].format(**cause)
    return fault + (' (suspected)' if cause['label'] == 'suspected' else '')


def _finding(measurement):
    return f'  {measurement["id"]} ({measurement["label"]}): {measurement["reason"]}'


def _measurement(measurement):
    return [
        _finding(measurement),
        f'     measured: {measurement["value"]}, expected: {measurement["limit"]}',
        f'     manifest: {measurement["manifest_entry"] or "does not say which side is wrong"}',
    ]
