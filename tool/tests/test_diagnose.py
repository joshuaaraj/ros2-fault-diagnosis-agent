"""A recording and a manifest go in; report.json and the printed report come out."""
import hashlib

from conftest import MANIFEST, PUBLISHER, SUBSCRIBER, endpoint, pair, recording


def causes(answer):
    return [(c['fault_type'], c['location'], c['label']) for c in answer['root_causes']]


def test_absent_node_is_named_as_a_dead_node(run):
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER]))

    assert result.code == 0
    answer = result.report['answer']
    assert answer['outcome'] == 'diagnosed'
    assert causes(answer) == [('dead_node', '/talker', 'confirmed')]
    assert answer['unexplained_violations'] == []
    assert answer['source'] == 'rules'
    assert answer['fallback_reason'] is None


def test_dead_node_accounts_for_its_own_missing_endpoints(run):
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER]))

    failed = {m['id']: m for m in result.report['measurements'] if m['status'] == 'failed'}
    assert sorted(m['manifest_entry'] for m in failed.values()) == [
        'nodes: /talker', 'topics./chatter.publishers: /talker']
    (dismissed,) = result.report['rules_answer']['dismissed_symptoms']
    assert failed[dismissed['measurement']]['manifest_entry'].startswith('topics.')
    assert '/talker' in dismissed['reason']
    (cause,) = result.report['answer']['root_causes']
    assert cause['should_recover'] == [dismissed['measurement']]


def test_printed_report_leads_with_the_verdict_and_shows_its_evidence(run):
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER]))

    assert result.out == """\
Diagnosed: /talker is a dead node.
Blamed by: the rules

Evidence
  M1 (confirmed): /talker is not running
     measured: absent, expected: present
     manifest: nodes: /talker

Should recover once this is fixed
  M3 (confirmed): /talker does not publish /chatter

Checks: 2 failed, 2 passed
"""


def test_healthy_system_has_no_fault(run):
    result = run(recording())

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.report['answer']['root_causes'] == []
    assert result.out == """\
No fault found.
Answered by: the rules

Checks: 0 failed, 4 passed
"""


def test_missing_endpoint_of_a_running_node_is_left_unexplained(run):
    result = run(recording(endpoints=[SUBSCRIBER]))

    answer = result.report['answer']
    assert answer['outcome'] == "I don't know"
    assert answer['root_causes'] == []
    assert answer['unexplained_violations'] == ['M3']
    assert result.out.startswith("I don't know")
    assert 'M3 (confirmed): /talker does not publish /chatter' in result.out


def test_missing_endpoint_is_only_suspected_if_an_endpoints_node_is_unknown(run):
    unknown = dict(PUBLISHER, node=None)
    result = run(recording(endpoints=[unknown, SUBSCRIBER]))

    assert result.report['answer']['unexplained_violations'] == ['M3']
    assert 'M3 (suspected): /talker does not publish /chatter' in result.out


def test_cause_beside_an_unexplained_violation_is_partly_diagnosed(run):
    result = run(recording(nodes=['/listener'], endpoints=[]))

    answer = result.report['answer']
    assert answer['outcome'] == 'partly diagnosed'
    assert causes(answer) == [('dead_node', '/talker', 'confirmed')]
    assert answer['unexplained_violations'] == ['M4']
    assert result.out.startswith('Partly diagnosed: /talker is a dead node.')


def test_every_dead_node_is_named(run):
    result = run(recording(nodes=[], endpoints=[]))

    assert causes(result.report['answer']) == [
        ('dead_node', '/talker', 'confirmed'), ('dead_node', '/listener', 'confirmed')]
    assert 'No node was visible at all' in result.out


def test_unlisted_nodes_and_topics_are_noted_but_are_no_fault(run):
    result = run(recording(
        nodes=['/_hidden', '/extra', '/listener', '/talker'],
        endpoints=[PUBLISHER, SUBSCRIBER, endpoint('publisher', '/extra'),
                   endpoint('publisher', '/extra', '/other')]))

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.report['notes']['unlisted_nodes'] == ['/_hidden', '/extra']
    assert result.report['notes']['unlisted_topics'] == ['/other']
    assert '/extra' in result.out and '/other' in result.out


def test_what_the_manifest_leaves_out_is_not_checked(run):
    result = run(recording(nodes=[], endpoints=[]), manifest='nodes: [/listener]\n')

    assert [m['manifest_entry'] for m in result.report['measurements']] == ['nodes: /listener']


def test_report_identifies_what_it_was_made_from(run):
    result = run(recording())

    report = result.report
    assert report['schema_version'] == 1
    assert report['variant'] == 'rules-only'
    assert report['recording'] == {
        'path': str(result.recording_path),
        'sha256': hashlib.sha256(result.recording_path.read_bytes()).hexdigest()}
    assert report['manifest'] == {
        'path': str(result.manifest_path),
        'sha256': hashlib.sha256(MANIFEST.encode()).hexdigest()}
    assert report['evidence'] == [] and report['llm'] is None


def test_diagnosing_a_recording_again_gives_the_same_answer_in_a_new_folder(run):
    dead = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])
    first, second = run(dead), run(dead)

    assert first.report['report_id'] != second.report['report_id']
    for report in (first.report, second.report):
        del report['report_id']
    assert first.report == second.report
    assert first.out == second.out


def test_unusable_recording_gives_a_clear_error(run):
    other_versions = [dict(recording(), schema_version=version) for version in (1, 3)]
    incomplete = recording()
    del incomplete['nodes']
    malformed = recording(endpoints=[dict(PUBLISHER, topic=None)])
    no_pairs = recording()
    del no_pairs['qos_pairs']
    dangling = recording(endpoints=[PUBLISHER], qos_pairs=[pair(PUBLISHER, SUBSCRIBER)])
    for bad in ('{"nodes": [', '[]', *other_versions, incomplete, malformed, no_pairs, dangling):
        result = run(bad)
        assert result.code == 2
        assert 'recording.json' in result.err
        assert result.report is None and result.out == ''
