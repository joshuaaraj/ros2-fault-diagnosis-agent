"""Builds report.json, and renders the printed report from nothing else."""
from fault_diagnosis.checks import measure
from fault_diagnosis.files import new_id
from fault_diagnosis.manifest import parse_manifest
from fault_diagnosis.recording import parse_recording
from fault_diagnosis.rules import apply_rules

SCHEMA_VERSION = 1

FAULTS = {'dead_node': 'a dead node'}
SOURCES = {'rules': 'the rules'}

# Topics that every ROS node brings with it, so a manifest doesn't need to list them.
ROS_TOPICS = {'/rosout', '/parameter_events'}
TF_TOPICS = {'/tf', '/tf_static'}


def build_report(recording_file, manifest_file):
    """Diagnose a recording. Both arguments are InputFiles."""
    manifest = parse_manifest(manifest_file)
    recording = parse_recording(recording_file)
    measurements = measure(recording, manifest)
    rules_answer = apply_rules(measurements)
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
    }


def render(report):
    """Return the printed report."""
    answer = report['answer']
    measurements = {m['id']: m for m in report['measurements']}
    causes = answer['root_causes']
    source = SOURCES[answer['source']]

    sections = [[_verdict(answer), f'{"Blamed" if causes else "Answered"} by: {source}']]
    if causes:
        sections.append(['Evidence'] + [
            line for cause in causes for i in cause['evidence']
            for line in _measurement(measurements[i])])
    recovering = [measurements[i] for cause in causes for i in cause['should_recover']]
    if recovering:
        sections.append(
            ['Should recover once this is fixed'] + [_finding(m) for m in recovering])
    if answer['unexplained_violations']:
        sections.append(['Unexplained'] + [
            line for i in answer['unexplained_violations']
            for line in _measurement(measurements[i])])

    notes = report['notes']
    lines = []
    if notes['no_nodes_seen']:
        lines.append("No node was visible at all. Check that the tool shares the system's "
                     'network and ROS_DOMAIN_ID.')
    for kind in ('nodes', 'topics'):
        if notes[f'unlisted_{kind}']:
            lines.append(f'Not in the manifest, and not a fault: {kind} '
                         + ', '.join(notes[f'unlisted_{kind}']))
    if lines:
        sections.append(lines)

    statuses = [m['status'] for m in report['measurements']]
    sections.append([
        f'Checks: {statuses.count("failed")} failed, {statuses.count("passed")} passed'])
    return '\n\n'.join('\n'.join(section) for section in sections) + '\n'


def _verdict(answer):
    outcome = answer['outcome']
    outcome = outcome[0].upper() + outcome[1:]
    causes = ', '.join(
        f'{cause["location"]} is {FAULTS[cause["fault_type"]]}' for cause in answer['root_causes'])
    if causes:
        return f'{outcome}: {causes}.'
    if answer['unexplained_violations']:
        return f'{outcome}: checks failed, but no known fault explains them.'
    return f'{outcome}.'


def _finding(measurement):
    return f'  {measurement["id"]} ({measurement["label"]}): {measurement["reason"]}'


def _measurement(measurement):
    return [
        _finding(measurement),
        f'     measured: {measurement["value"]}, expected: {measurement["limit"]}',
        f'     manifest: {measurement["manifest_entry"]}',
    ]
