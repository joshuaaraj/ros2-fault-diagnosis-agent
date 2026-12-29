"""LLM-only: a scripted LLM reads the measurements, looks things up and submits a diagnosis."""
import json
import re
from pathlib import Path

import pytest

from conftest import (
    MANIFEST, PUBLISHER, RELIABILITY, SUBSCRIBER, WINDOW_START_NS, call, cause, causes, endpoint,
    heard, pair, recording, submit, transforms)
from fault_diagnosis import investigation

DEAD = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])


def test_correct_answer_is_reported_with_what_it_rests_on(ask):
    result = ask(
        DEAD,
        [call('list_nodes')],
        [submit(cause('dead_node', '/talker', explains=['M1', 'M3', 'M5'], evidence=['M1', 'E1'],
                      reason='The talker is not in the graph.'))])

    assert result.code == 0
    assert result.report['variant'] == 'LLM-only'
    answer = result.report['answer']
    assert answer['outcome'] == 'diagnosed'
    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert answer['source'] == 'llm' and answer['fallback_reason'] is None
    assert result.report['rules_answer'] is None


def test_printed_report_separates_measurements_lookups_and_reasoning(ask):
    result = ask(
        DEAD,
        [call('list_nodes'), call('get_topic', topic='/chatter')],
        [submit(cause('dead_node', '/talker', explains=['M1', 'M3'], evidence=['M1', 'E1'],
                      reason='The talker is\n not in the graph.\x1b'))])

    lines = result.out.splitlines()
    timing = lines.pop(next(i for i, line in enumerate(lines) if line.startswith('LLM: ')))
    assert timing.startswith('LLM: qwen3.5:9b, turns: 2, tool calls: 3, tokens: 220, time: ')
    assert '\n'.join(lines) == """\
Diagnosed: /talker is a dead node.
Blamed by: the LLM

Measured
  M1 (confirmed): /talker is not running
     measured: absent, expected: present
     manifest: nodes: /talker
  M3 (confirmed): /talker does not publish /chatter
     measured: absent, expected: present
     manifest: topics./chatter.publishers: /talker

Measured, but not mentioned by the LLM
  M5 (confirmed): /chatter is silent
     measured: 0.00 Hz, expected: at least 5 Hz
     manifest: topics./chatter.min_rate_hz: 5

Looked up by the LLM in the same recording
  E1: live nodes: 1, not in the manifest: 0, joined: 0, left: 0
  E2: /chatter: publishers: 0, subscribers: 1, rate: 0.00 Hz, longest gap: 15.00 s

The LLM's reasoning, not checked
  /talker is a dead node: "The talker is not in the graph."
     explains: M1, M3; evidence: M1, E1


Checks: 3 failed, 2 passed"""


def errors(result):
    return [c['result']['error'] for c in result.report['llm']['other_calls']
            if 'error' in c['result']]


# What it can answer.

def test_no_fault_found(ask):
    result = ask(recording(), [submit()])

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.report['answer']['root_causes'] == []
    assert result.out.startswith('No fault found.\nAnswered by: the LLM\n')


def test_unexplained_violations_give_i_dont_know(ask):
    result = ask(DEAD, [submit(unexplained=['M1'], unexplained_reason='Nothing shows why.')])

    answer = result.report['answer']
    assert answer['outcome'] == "I don't know"
    assert answer['unexplained_violations'] == ['M1']
    assert result.out.startswith("I don't know.\n")
    assert 'M1 unexplained: "Nothing shows why."' in result.out


def test_violations_that_the_llm_misses_are_printed_but_do_not_change_its_answer(ask):
    result = ask(DEAD, [submit()])

    assert result.report['answer']['outcome'] == 'no fault found'
    missed = result.out.partition('Measured, but not mentioned by the LLM')[2]
    assert 'M1 (confirmed): /talker is not running' in missed


def test_llm_is_asked_even_if_nothing_looks_wrong(ask, ollama):
    ask(recording(), [submit()])

    assert len(ollama.requests) == 1


# Labels come from the checks.

@pytest.mark.parametrize('evidence, label', [(['M1'], 'confirmed'), (['M2'], 'suspected')])
def test_a_cause_is_only_confirmed_by_a_measurement_that_proves_it(ask, evidence, label):
    result = ask(DEAD, [submit(cause('dead_node', '/talker', explains=['M5'],
                                     evidence=evidence))])

    assert causes(result) == [('dead_node', '/talker', None, label)]


def test_a_measurement_does_not_confirm_another_fault_than_it_proves(ask):
    result = ask(DEAD, [submit(
        cause('dead_node', '/listener', explains=['M1']),
        cause('slow_publisher', '/talker', topic='/chatter', explains=['M1', 'M5']))])

    assert [c['label'] for c in result.report['answer']['root_causes']] == ['suspected'] * 2


def test_the_llm_cannot_set_a_label(ask):
    claim = {**cause('dead_node', '/listener', explains=['M5']), 'label': 'confirmed'}

    assert causes(ask(DEAD, [submit(claim)])) == [('dead_node', '/listener', None, 'suspected')]


@pytest.mark.parametrize('topic', ['/a', None])
def test_slow_publisher_is_confirmed_for_one_topic_or_for_several(ask, topic):
    manifest = """\
nodes: [/talker]
topics:
  /a: {publishers: [/talker], min_rate_hz: 5}
  /b: {publishers: [/talker], min_rate_hz: 5}
"""
    slow = recording(nodes=['/talker'],
                     endpoints=[endpoint('publisher', '/talker', t) for t in ('/a', '/b')],
                     topics={'/a': heard(1), '/b': heard(1)})
    where = {'topic': topic} if topic else {}
    result = ask(slow, [submit(
        cause('slow_publisher', '/talker', explains=['M4', 'M5'], **where))], manifest=manifest)

    assert causes(result) == [('slow_publisher', '/talker', topic, 'confirmed')]


# Names.

def test_missing_slash_is_added_in_tool_calls_and_in_the_answer(ask, ollama):
    result = ask(
        DEAD,
        [call('get_node', node='talker'), call('get_topic', topic='chatter')],
        [submit(cause('wrong_remap', 'talker', topic='chatter', explains=['M3']))])

    node, topic, *_ = [e['result'] for e in result.report['evidence']]
    assert node['node'] == '/talker' and topic['topic'] == '/chatter'
    assert causes(result) == [('wrong_remap', '/talker', '/chatter', 'suspected')]


def test_unknown_names_are_errors_that_point_to_valid_ones(ask, ollama):
    result = ask(
        DEAD,
        [call('get_node', node='/talkr'), call('get_topic', topic='/x'),
         call('get_frame', child='x'), call('shell', command='ls'), call('get_node')],
        [submit(cause('dead_node', '/ghost', explains=['M1']))],
        [submit(cause('dead_node', '/talker', explains=['M1']))])

    node, topic, frame, tool, argument, submission = errors(result)
    assert "no node '/talkr'; the nodes are /talker, /listener" in node
    assert '/chatter' in topic
    assert 'nor any other frame' in frame
    assert 'list_nodes, get_node, get_topic, get_frame, submit_diagnosis' in tool
    assert 'exactly one argument, node' in argument
    assert "no node '/ghost'" in submission and '/talker' in submission
    assert [r.get('error') for r in ollama.results()] == errors(result)
    assert result.report['evidence'] == []
    assert result.report['llm']['tool_calls'] == 7
    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]


def test_an_error_does_not_list_every_name(ask):
    many = recording(nodes=[f'/node_{i:03}' for i in range(500)], endpoints=[])
    result = ask(many, [call('get_node', node='/node_9')], [submit()])

    (error,) = errors(result)
    assert 'more' in error and len(error) < 1000


# The form of a submission.

@pytest.mark.parametrize('bad, says', [
    (cause('crash', '/talker', explains=['M1']), 'fault_type must be one of dead_node'),
    (cause('dead_node', '/talker', explains=['M99']), 'M99'),
    (cause('dead_node', '/talker', explains=['E1']), 'measurements (M)'),
    (cause('dead_node', '/talker', explains=['M1'], evidence=['E1']), 'E1'),
    (cause('dead_node', '/talker', explains=[], evidence=['M1']), 'at least one violation'),
    (cause('dead_node', '/talker', explains=['M1'], reason=' '), 'a reason is required'),
    (cause('qos_mismatch', '/talker', explains=['M1']), 'a topic is required'),
    (cause('stale_tf', '/talker', explains=['M1']), 'a frame is required'),
    ({'fault_type': ['dead_node']}, 'fault_type must be one of'),
    ('dead_node', 'must be an object'),
])
def test_a_cause_in_the_wrong_form_is_sent_back(ask, bad, says):
    result = ask(DEAD, [submit(bad)], [submit()])

    (error,) = errors(result)
    assert says in error
    assert result.report['answer']['outcome'] == 'no fault found'


@pytest.mark.parametrize('arguments, says', [
    ({}, 'root_causes must be a list'),
    ({'root_causes': [], 'unexplained': ['M1']}, 'unexplained_reason is required'),
    ({'root_causes': [cause('dead_node', '/talker', explains=['M1'])],
      'unexplained': ['M1'], 'unexplained_reason': 'x'}, 'both explained'),
    ({'root_causes': [cause('dead_node', '/talker', explains=['M1'])] * 2, 'unexplained': []},
     'listed twice'),
])
def test_a_submission_in_the_wrong_form_is_sent_back(ask, arguments, says):
    result = ask(DEAD, [call('submit_diagnosis', **arguments)], [submit()])

    (error,) = errors(result)
    assert says in error


def test_evidence_can_only_be_cited_after_it_was_seen(ask):
    claim = submit(cause('dead_node', '/talker', explains=['M1'], evidence=['E1']))
    result = ask(DEAD, [call('list_nodes'), claim], [claim])

    assert len(errors(result)) == 1
    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]


def test_a_check_that_was_not_run_is_no_violation(ask):
    unheard = recording(topics={'/chatter': {**heard(0), 'problem': 'its type is not installed'}})
    result = ask(unheard, [submit(unexplained=['M5'], unexplained_reason='x')], [submit()])

    (error,) = errors(result)
    assert 'M5 could not be checked' in error
    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'


def test_a_wrong_claim_in_the_right_form_is_accepted_without_a_hint(ask):
    # M2 passed. To say so would tell the LLM which measurements are violations.
    result = ask(DEAD, [submit(cause('dead_node', '/listener', explains=['M2']))])

    assert errors(result) == []
    assert 'M2 (passed): /listener is running' in result.out


# What it can look up.

def test_list_nodes(ask):
    changes = [{'t_s': 2.5, 'change': 'appeared', 'node': '/extra'},
               {'t_s': 3.5, 'change': 'disappeared', 'node': '/gone'},
               {'t_s': 3.5, 'change': 'disappeared', 'endpoint': PUBLISHER}]
    result = ask(recording(nodes=['/extra', '/listener'], changes=changes),
                 [call('list_nodes')], [submit()])

    (found,) = result.report['evidence']
    assert found == {
        'id': 'E1', 'tool': 'list_nodes', 'arguments': {},
        'result': {
            'nodes': [{'node': '/extra', 'in_manifest': False},
                      {'node': '/listener', 'in_manifest': True}],
            'joined': [{'node': '/extra', 'at_s': 2.5}], 'left': [{'node': '/gone', 'at_s': 3.5}]},
        'summary': 'live nodes: 2, not in the manifest: 1, joined: 1, left: 1'}


def test_get_node(ask):
    result = ask(recording(responding={'/talker': False}),
                 [call('get_node', node='/talker')], [submit()])

    (found,) = result.report['evidence']
    assert found['result'] == {
        'node': '/talker', 'in_graph': True, 'answered_parameter_call': False,
        'publishes': ['/chatter'], 'subscribes_to': []}


def test_get_topic(ask):
    probed = heard(10, lost=lambda t_s: 5 < t_s < 5.2)
    probed['messages'] = [[arrived, sent, n, sent - 250_000_000]
                          for arrived, sent, n, _ in probed['messages']]
    strict = endpoint('subscriber', '/listener')
    strict['qos'] |= {'deadline_ns': 500_000_000, 'lifespan_ns': 2**63 - 1}
    result = ask(recording(endpoints=[PUBLISHER, strict], topics={'/chatter': probed}),
                 [call('get_topic', topic='/chatter')], [submit()])

    (found,) = result.report['evidence']
    assert found['result'] == {
        'topic': '/chatter', 'types': ['std_msgs/msg/String'],
        'publishers': [
            {'node': '/talker', 'reliability': 'reliable', 'durability': 'volatile'}],
        'subscribers': [{'node': '/listener', 'reliability': 'reliable', 'durability': 'volatile',
                         'deadline_s': 0.5}],
        'rate_hz': 10.0, 'messages_received': 148, 'messages_missed_by_this_tool': 2,
        'messages_perhaps_missed': 0, 'longest_gap_s': 0.3,
        'header_stamp_age_when_sent_s': {'median': 0.25, 'max': 0.25}}


def test_silence_that_the_tool_may_have_caused_is_not_reported_as_a_gap(ask):
    unheard = recording(topics={'/chatter': {**heard(0), 'problem': 'its type is not installed'}})
    result = ask(unheard, [call('get_topic', topic='/chatter')], [submit()])

    (found,) = result.report['evidence']
    assert found['result']['rate_hz'] is None and found['result']['longest_gap_s'] is None
    assert found['result']['missed_unknown_because'] == 'its type is not installed'


FRAMES = """\
frames:
  - {parent: world, child: base, publisher: /tf_node, max_age_s: 0.5}
  - {parent: base, child: mount, publisher: /tf_node, static: true}
  - {parent: base, child: lost, publisher: /tf_node, max_age_s: 0.5}
"""
TF = [endpoint('publisher', '/tf_node', '/tf', type='tf2_msgs/msg/TFMessage')]


def test_get_frame(ask):
    result = ask(recording(nodes=['/tf_node'], endpoints=TF,
                           topics={'/tf': transforms(10, 'base', stamp_age_s=0.2)}),
                 [call('get_frame', child='/base'), call('get_frame', child='lost'),
                  call('get_frame', child='mount')], [submit()], manifest=FRAMES)

    base, lost, mount = [e['result'] for e in result.report['evidence']]
    assert base == {
        'frame': 'base', 'arrived': True, 'parents': ['world'], 'topic': '/tf',
        'nodes_publishing_on_topic': ['/tf_node'], 'worst_age_s': pytest.approx(0.3, abs=0.01),
        'stamp_age_when_sent_s': 0.2, 'transforms_missed_by_this_tool': 0,
        'median_update_interval_s': 0.1,
        'longest_update_interval_s': 0.1}
    assert lost['arrived'] is False and lost['parents'] == []
    assert mount['topic'] == '/tf_static' and mount['age'].startswith('none')


def look_up_base(ask, probed, topic='/tf', manifest=FRAMES):
    tf = endpoint('publisher', '/tf_node', topic, type='tf2_msgs/msg/TFMessage')
    result = ask(recording(nodes=['/tf_node'], endpoints=[tf], topics={topic: probed}),
                 [call('get_frame', child='base')], [submit()], manifest=manifest)
    return result.report['evidence'][0]['result']


def test_a_stamp_in_the_future_is_not_shown_as_old(ask):
    assert look_up_base(ask, transforms(10, 'base', stamp_age_s=-2))['stamp_age_when_sent_s'] == -2


def test_get_frame_says_how_many_transforms_the_tool_missed(ask):
    found = look_up_base(ask, transforms(10, 'base', lost=lambda t_s: 4 < t_s < 12))

    assert found['longest_update_interval_s'] > 8
    assert found['transforms_missed_by_this_tool'] == 80


def test_a_moving_frame_that_comes_as_a_static_one_has_an_age(ask):
    found = look_up_base(ask, transforms(10, 'base', end_s=1), '/tf_static')

    assert found['topic'] == '/tf_static' and found['worst_age_s'] > 13
    assert found['median_update_interval_s'] == 0.1


def test_get_topic_shows_a_publisher_that_left(ask):
    left = {'t_s': 5.0, 'change': 'disappeared', 'endpoint': PUBLISHER}
    result = ask(recording(endpoints=[SUBSCRIBER], changes=[left]),
                 [call('get_topic', topic='/chatter')], [submit()])

    assert result.report['evidence'][0]['result']['left'] == [
        {'node': '/talker', 'kind': 'publisher', 'at_s': 5.0}]


def test_long_results_are_trimmed_and_say_what_was_left_out(ask, ollama):
    many = [endpoint('subscriber', f'/listener_{i:03}') for i in range(200)]
    result = ask(recording(nodes=['/talker'], endpoints=[PUBLISHER, *many]),
                 [call('get_topic', topic='/chatter')], [submit()])

    (seen,) = ollama.results()
    left_out = int(re.fullmatch(r'(\d+) of 200', seen['left_out']['subscribers'])[1])
    assert len(seen['subscribers']) == 200 - left_out > 0
    assert seen['publishers'] and 'publishers' not in seen['left_out']
    assert len(json.dumps(seen)) < 3100
    assert {'id': 'E1', **result.report['evidence'][0]['result']} == seen


def test_older_results_stay_in_the_conversation(ask, ollama):
    ask(recording(), *[[call('list_nodes')]] * 5, [submit()])

    assert [r['id'] for r in ollama.results()] == ['E1', 'E2', 'E3', 'E4', 'E5']
    assert ollama.requests[-1]['truncate'] is False and ollama.requests[-1]['shift'] is False


# What it is told.

def told(ollama):
    system, user = ollama.requests[0]['messages'][:2]
    return system['content'], user['content']


BROKEN = """\
nodes: [/talker, /listener, /tf_node, /absent]
topics:
  /chatter:
    type: std_msgs/msg/String
    publishers: [/talker]
    subscribers: [/listener]
    min_rate_hz: 5
    reliability: reliable
  /missing: {publishers: [/talker], min_rate_hz: 5}
""" + FRAMES


def broken():
    weak = endpoint('publisher', '/talker', reliability='best_effort')
    remapped = endpoint('publisher', '/talker', '/other')
    return recording(
        nodes=['/listener', '/talker', '/tf_node'],
        endpoints=[weak, SUBSCRIBER, remapped, *TF], responding={'/talker': False},
        qos_pairs=[pair(weak, SUBSCRIBER, RELIABILITY)],
        topics={'/chatter': heard(1), '/tf': transforms(10, 'base', stamp_age_s=2, parent='odd')})


def test_the_input_holds_every_measurement_but_no_verdict(ask, ollama):
    result = ask(broken(), [submit()], manifest=BROKEN)

    system, user = told(ollama)
    measurements = result.report['measurements']
    failed = [m for m in measurements if m['status'] == 'failed']
    assert {m['check'] for m in failed} >= {
        'node_running', 'publisher_exists', 'qos_compatible', 'min_rate', 'max_age', 'frame_parent'}
    assert re.findall(r'^(M\d+):', user, re.MULTILINE) == [m['id'] for m in measurements]
    for m in failed:
        assert m['reason'] not in user
    for word in ('fail', 'pass', 'confirmed', 'suspected', 'violat', 'too old', 'silent', 'dead',
                 'symptom', 'should', 'root', 'proves', 'instead'):
        assert word not in user.replace('passes', ''), word


def test_what_it_is_told_beside_the_measurements_does_not_depend_on_them(ask, ollama):
    ask(broken(), [submit()], manifest=BROKEN)
    system, tools = told(ollama)[0], ollama.requests[0]['tools']
    ask(recording(), [submit()])

    assert (told(ollama)[0], ollama.requests[0]['tools']) == (system, tools)


def test_measurements_are_worded_alike_whether_or_not_they_pass(ask, ollama):
    ask(DEAD, [submit()])

    assert told(ollama)[1].partition('Measurements:\n')[2] == """\
M1: node /talker: absent (intended: present)
M2: node /listener: present (intended: present)
M3: /talker as a publisher of /chatter: absent (intended: present)
M4: /listener as a subscriber to /chatter: present (intended: present)
M5: rate of /chatter: 0.00 Hz (intended: at least 5 Hz)"""


def test_qos_is_worded_alike_whether_or_not_it_is_compatible(ask, ollama):
    weak = endpoint('publisher', '/talker', reliability='best_effort')
    ask(recording(endpoints=[weak, SUBSCRIBER], qos_pairs=[pair(weak, SUBSCRIBER, RELIABILITY)]),
        [submit()])
    broken_line = 'QoS of /talker and /listener on /chatter: incompatible (reliability)'
    assert f'{broken_line} (intended: compatible)' in told(ollama)[1]

    result = ask(recording(qos_pairs=[pair(PUBLISHER, SUBSCRIBER)]),
                 [submit(unexplained=['M5'], unexplained_reason='x')])
    assert ('QoS of /talker and /listener on /chatter: compatible (intended: compatible)'
            in told(ollama)[1])
    assert 'which side is wrong' not in result.out


def test_checks_that_were_not_run_are_told_apart(ask, ollama):
    ask(recording(topics={'/chatter': {**heard(0), 'problem': 'its type is not installed'}}),
        [submit()])

    measured, _, not_run = told(ollama)[1].partition('Checks that could not be run')
    assert 'M5' not in measured
    assert 'its type is not installed' in not_run


def test_the_prompt_defines_the_faults_as_the_glossary_does(ask, ollama):
    ask(recording(), [submit()])

    system = told(ollama)[0]
    glossary = (Path(__file__).parents[2] / 'GLOSSARY.md').read_text()
    faults = glossary.partition('## Faults')[2].partition('\n## ')[0]
    definitions = re.findall(r'\*\*:\n(.+)', faults)
    assert len(definitions) == 5
    for definition in definitions:
        assert definition in system


def test_the_input_reveals_neither_a_benchmark_nor_when_it_was_recorded(ask, ollama):
    result = ask(DEAD, [submit()])

    sent = json.dumps(ollama.requests[0]).lower()
    for word in ('benchmark', 'inject', 'scenario', 'trial', '2026',
                 str(WINDOW_START_NS)[:8], str(result.recording_path)):
        assert word not in sent


# The model, and how the conversation ends.

def test_model_and_settings_are_sent_and_saved(ask, ollama):
    result = ask(recording(), [call('list_nodes')], [submit()], options=['--seed', '7'])

    request = ollama.requests[0]
    assert request['model'] == 'qwen3.5:9b' and request['think'] is False
    # The temperature stays as shipped, so it isn't sent.
    assert request['options'] == {'num_ctx': 32768, 'presence_penalty': 0, 'seed': 7}
    llm = result.report['llm']
    assert llm['model'] == 'qwen3.5:9b' and llm['build'] == ollama.build and llm['seed'] == 7
    assert llm['settings'] == {
        'temperature': 1, 'presence_penalty': 0, 'num_ctx': 32768, 'think': False}
    assert (llm['turns'], llm['tool_calls'], llm['tokens']) == (2, 2, 220)
    assert llm['time_s'] >= 0
    assert llm['stopped_because'] == 'submitted'


def test_a_random_seed_is_saved(ask, ollama):
    result = ask(recording(), [submit()])

    assert result.report['llm']['seed'] == ollama.requests[0]['options']['seed']


def test_transcript_holds_the_whole_conversation(ask, ollama):
    result = ask(DEAD, {'content': 'Let me see.', 'thinking': 'Hm.'}, [call('list_nodes')],
                 [submit()])

    tools, *messages = result.transcript
    assert [t['name'] for t in tools['tools']] == [
        'list_nodes', 'get_node', 'get_topic', 'get_frame', 'submit_diagnosis']
    assert [m['role'] for m in messages] == [
        'system', 'user', 'assistant', 'user', 'assistant', 'tool', 'assistant', 'tool']
    assert messages[2]['content'] == 'Let me see.' and messages[2]['thinking'] == 'Hm.'
    assert messages[1]['content'] == told(ollama)[1]
    assert messages[6]['tool_calls'][0]['name'] == 'submit_diagnosis'


def test_it_gives_up_after_12_turns(ask, ollama):
    result = ask(DEAD, [call('list_nodes')])

    assert len(ollama.requests) == 12
    assert result.code == 0
    answer = result.report['answer']
    assert (answer['outcome'], answer['root_causes'], answer['fallback_reason']) == (
        'no answer', [], None)
    assert result.report['llm']['stopped_because'] == 'turn limit'
    assert result.out.startswith(
        'No answer: the LLM submitted no diagnosis within 12 turns.\nAsked: the LLM')
    assert len(result.transcript) == 1 + 2 + 2 * 12


def test_it_gives_up_when_the_time_is_over(ask, ollama, monkeypatch):
    monkeypatch.setattr(investigation, 'MAX_S', 0.2)
    ollama.delay_s = 1
    result = ask(DEAD, [submit()])

    assert result.report['answer']['outcome'] == 'no answer'
    assert result.report['llm']['stopped_because'] == 'time limit'


@pytest.mark.parametrize('reply, says', [
    ({'error': 'the input is too long'}, 'the input is too long'),
    ({'done_reason': 'length'}, 'the context is full'),
    ({'tool_calls': [call(['x'])]}, 'not a chat message'),
    ({'tool_calls': 'x'}, 'not a chat message'),
])
def test_an_error_of_the_llm_gives_no_answer(ask, reply, says):
    result = ask(DEAD, [call('list_nodes')], reply)

    assert result.report['answer']['outcome'] == 'no answer'
    assert result.report['llm']['stopped_because'] == 'LLM error'
    assert says in result.out.splitlines()[0]
    assert len(result.report['evidence']) == 1
    assert result.transcript


def test_an_unusable_model_is_an_error_before_anything_is_saved(ask, run, ollama):
    absent = ask(DEAD, [submit()], options=['--model', 'absent'])
    ollama.capabilities = ['completion']
    toolless = ask(DEAD, [submit()])
    ollama.build = 'f' * 64
    other_build = ask(DEAD, [submit()])
    unreachable = run(DEAD, MANIFEST, '--variant', 'LLM-only', '--ollama-url', 'http://127.0.0.1:9')

    for result, says in ((absent, 'ollama pull absent:latest'), (toolless, 'cannot call tools'),
                         (other_build, 'ffffffffffff'), (unreachable, 'http://127.0.0.1:9')):
        assert result.code == 2 and result.report is None
        assert says in result.err


def test_another_model_can_be_chosen(ask, ollama):
    ollama.build = 'f' * 64
    result = ask(recording(), [submit()], options=['--model', 'other'])

    assert result.report['llm']['model'] == ollama.requests[0]['model'] == 'other:latest'
    assert result.report['llm']['build'] == 'f' * 64


def test_rules_only_is_the_default_and_never_contacts_a_model(run, ollama):
    result = run(DEAD, MANIFEST, '--ollama-url', ollama.url)

    assert result.report['variant'] == 'rules-only'
    assert result.report['llm'] is None and result.transcript is None
    assert ollama.requests == []


# Without a manifest.

ORPHAN = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])


def test_without_a_manifest_the_llm_gets_what_was_expected_and_observed(ask, ollama):
    dropout = {'t_s': 5.2, 'change': 'disappeared', 'node': '/talker'}
    tf = endpoint('publisher', '/listener', '/tf', type='tf2_msgs/msg/TFMessage')
    result = ask(
        recording(nodes=['/listener'], endpoints=[SUBSCRIBER, tf], changes=[dropout],
                  topics={'/tf': transforms(10, 'object', stamp_age_s=2)}),
        [call('list_nodes')], [submit()], manifest=None)

    system, user = (m['content'] for m in ollama.requests[0]['messages'])
    assert 'There is no manifest' in system and 'You get the manifest' not in system
    assert user.startswith('Measurements:\n')
    assert ('publisher of /chatter, to which /listener subscribes: no publisher '
            '(expected: a publisher)') in user
    assert "which is this tool's default)" in user
    assert '/talker left the ROS graph 5.2 s into the window' in user
    # Its age is a measurement; the observation of it would show whether it passed.
    observed = user.partition('Observations:\n')[2]
    assert '/tf' in observed and 'object' not in observed
    assert not re.search('fail|pass|violat|suspect|confirm|settle|given', user)
    assert result.report['evidence'][0]['result']['nodes'] == [{'node': '/listener'}]
    assert 'manifest' not in result.report['evidence'][0]['summary']


def test_without_a_manifest_frame_ages_are_worded_alike_whether_or_not_they_pass(ask, ollama):
    tf = endpoint('publisher', '/talker', '/tf', type='tf2_msgs/msg/TFMessage')
    told = []
    for age_s in (0, 2):
        ask(recording(nodes=['/talker'], endpoints=[tf],
                      topics={'/tf': transforms(10, 'object', stamp_age_s=age_s)}),
            [submit()], manifest=None)
        text = ollama.requests[0]['messages'][1]['content']
        told.append(re.sub(r'\d+\.\d+ s old|\d+% of the window \(', '', text))

    assert told[0] == told[1]


def test_without_a_manifest_a_dead_node_can_be_nameless(ask):
    result = ask(
        ORPHAN, [submit(cause('dead_node', None, topic='chatter', explains=['M1']))],
        manifest=None)

    assert causes(result) == [('dead_node', None, '/chatter', 'suspected')]
    (found,) = result.report['answer']['root_causes']
    assert found['settled_by'] == ['nodes', 'topics./chatter.publishers']
    assert result.out.startswith('Diagnosed: the unknown node that should publish /chatter '
                                 'is a dead node (suspected).\nBlamed by: the LLM\n')
    assert ('manifest: none given; nodes and topics./chatter.publishers would settle this'
            in result.out)


def test_a_nameless_dead_node_needs_a_topic_and_no_manifest(ask, ollama):
    nameless = cause('dead_node', None, explains=['M1'])
    without = ask(ORPHAN, [submit(nameless)], [submit()], manifest=None)
    # It must not sound as if a node had to be named after all.
    assert errors(without) == ['root_causes[0]: no node is named, so give the topic that the '
                               'unknown node should publish']

    given = ask(DEAD, [submit({**nameless, 'topic': '/chatter'})], [submit()])
    assert 'a node is required' in errors(given)[0]


def test_without_a_manifest_only_the_pair_is_proven_not_which_side_is_wrong(ask):
    weak = endpoint('publisher', '/talker', reliability='best_effort')
    result = ask(
        recording(endpoints=[weak, SUBSCRIBER], qos_pairs=[pair(weak, SUBSCRIBER, RELIABILITY)]),
        [submit(cause('qos_mismatch', '/talker', topic='/chatter', explains=['M2']))],
        manifest=None)

    assert causes(result) == [('qos_mismatch', '/talker', '/chatter', 'suspected')]
    assert 'M2 (confirmed): /talker offers best_effort' in result.out
    assert 'topics./chatter.reliability would settle this' in result.out


def test_without_a_manifest_a_healthy_system_has_no_fault(ask):
    result = ask(recording(qos_pairs=[pair(PUBLISHER, SUBSCRIBER)]), [submit()], manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.report['manifest'] is None
    assert 'Observed, and not a fault by itself' in result.out


def test_without_a_manifest_or_anything_heard_the_checks_are_incomplete(ask):
    result = ask(recording(nodes=[], endpoints=[], rosout=False), [submit()], manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
