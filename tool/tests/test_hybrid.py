"""Hybrid: the rules diagnose, and a scripted LLM reviews their answer."""
import pytest

from conftest import (
    MANIFEST, PUBLISHER, RELIABILITY, SUBSCRIBER, call, cause, causes, endpoint, errors, heard,
    pair, recording, submit, transforms)
from fault_diagnosis import investigation

DEAD = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])
# M1: /talker is absent. M3: so is its publisher. M5: /chatter is silent.
AGREE = submit(cause('dead_node', '/talker', explains=['M1', 'M3', 'M5'], evidence=['M1']))
LOOK = call('list_nodes')

# /b is made from /a, and both are too slow, so the rules blame /source alone.
CHAIN_MANIFEST = """\
nodes: [/source, /filter]
topics:
  /a: {publishers: [/source], subscribers: [/filter], min_rate_hz: 5}
  /b: {publishers: [/filter], min_rate_hz: 5}
"""
CHAIN = recording(
    nodes=['/filter', '/source'],
    endpoints=[endpoint('publisher', '/source', '/a'), endpoint('subscriber', '/filter', '/a'),
               endpoint('publisher', '/filter', '/b')],
    topics={'/a': heard(2), '/b': heard(1)})
SOURCE = {'fault_type': 'slow_publisher', 'node': '/source', 'topic': '/a'}
FILTER = {'fault_type': 'slow_publisher', 'node': '/filter', 'topic': '/b'}


def blamed_by(result):
    return [c['blamed_by'] for c in result.report['answer']['root_causes']]


def told(ollama):
    return ollama.requests[0]['messages'][1]['content']


# What the LLM can answer.

def test_agreeing_blames_both(review):
    result = review(DEAD, [AGREE])

    assert result.code == 0 and result.report['variant'] == 'hybrid'
    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert blamed_by(result) == [['rules', 'llm']]
    answer = result.report['answer']
    assert (answer['source'], answer['fallback_reason']) == ('llm', None)
    assert result.report['rules_answer']['root_causes'][0]['location'] == '/talker'
    assert result.report['rejected'] == []
    assert result.out.startswith(
        'Diagnosed: /talker is a dead node.\nBlamed by: the rules and the LLM\n')
    assert 'Rejected' not in result.out


def test_overruling_shows_the_cause_and_reasoning_of_the_rules_as_rejected(review):
    result = review(DEAD, [submit(cause(
        'dead_node', '/listener', explains=['M1', 'M3', 'M5'], reason='It hung.'))])

    assert causes(result) == [('dead_node', '/listener', None, 'suspected')]
    assert blamed_by(result) == [['llm']]
    assert result.out.startswith(
        'Diagnosed: /listener is a dead node (suspected).\nBlamed by: the LLM only\n')
    (rejected,) = result.report['rejected']
    assert rejected['cause']['location'] == '/talker' and rejected['cause_kept'] is False
    assert """\
The rules' reasoning, rejected by the LLM
  /talker is a dead node
     evidence: M1; should recover: M3, M5
     M3: /talker is not running, so it has no endpoints
     M5: downstream of M1 (/talker is not running): /talker -> /chatter
""" in result.out


def test_two_causes_are_each_said_to_be_blamed_by_whom(review):
    result = review(CHAIN, [submit(cause(**SOURCE, explains=['M6']),
                                   cause(**FILTER, explains=['M7']))], manifest=CHAIN_MANIFEST)

    assert blamed_by(result) == [['rules', 'llm'], ['llm']]
    assert result.out.splitlines()[1:3] == [
        'Blamed by: the rules and the LLM (/source is a slow publisher on /a)',
        'Blamed by: the LLM only (/filter is a slow publisher on /b (suspected))']
    # The rules blamed /source too, but said that /b was its symptom.
    (rejected,) = result.report['rejected']
    assert rejected['cause_kept'] is True and rejected['violations'] == ['M7']
    assert """\
  /source is a slow publisher on /a: accepted, but not as the cause of M7
     M7: downstream of M6 (""" in result.out


def test_partly_diagnosed(review):
    result = review(CHAIN, [submit(
        cause(**SOURCE, explains=['M6']), unexplained=['M7'], unexplained_reason='Unclear.')],
        manifest=CHAIN_MANIFEST)

    assert result.report['answer']['outcome'] == 'partly diagnosed'
    assert blamed_by(result) == [['rules', 'llm']]
    assert 'M7 unexplained: "Unclear."' in result.out
    assert 'accepted, but not as the cause of M7' in result.out


def test_i_dont_know_is_final_and_lists_what_was_looked_up(review):
    dont_know = submit(unexplained=['M1', 'M3', 'M5'], unexplained_reason='Nothing shows why.')
    result = review(DEAD, [LOOK], [dont_know])

    answer = result.report['answer']
    assert (answer['outcome'], answer['source']) == ("I don't know", 'llm')
    assert answer['root_causes'] == [] and answer['fallback_reason'] is None
    assert result.out.startswith("I don't know.\nAnswered by: the LLM\n")
    assert 'Looked up by the LLM in the same recording\n  E1: live nodes: 1' in result.out
    assert "rejected by the LLM\n  /talker is a dead node\n" in result.out

    assert ('Looked up by the LLM in the same recording\n  nothing\n'
            in review(DEAD, [dont_know]).out)


UNLISTED = """\
nodes: [/listener]
topics:
  /chatter: {subscribers: [/listener], min_rate_hz: 5}
"""


def test_it_says_if_the_rules_named_no_cause(review, ollama):
    unknown = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])
    result = review(unknown, [submit(cause('dead_node', '/listener', explains=['M3']))],
                    manifest=UNLISTED)

    assert result.report['rules_answer']['root_causes'] == []
    assert result.out.splitlines()[1:3] == [
        'Blamed by: the LLM only', 'The rules named no cause.']
    assert 'The rules named no root cause.' in told(ollama)
    assert 'left M3 unexplained' in told(ollama)


# Which faults are the same.

def test_one_side_of_a_mismatch_agrees_with_rules_that_could_not_tell_the_sides_apart(review):
    weak = endpoint('publisher', '/talker', reliability='best_effort')
    mismatch = recording(
        endpoints=[weak, SUBSCRIBER], qos_pairs=[pair(weak, SUBSCRIBER, RELIABILITY)])
    result = review(mismatch, [submit(
        cause('qos_mismatch', '/talker', topic='/chatter', explains=['M2']))], manifest=None)

    assert result.report['rules_answer']['root_causes'][0]['location'] == ['/talker', '/listener']
    assert blamed_by(result) == [['rules', 'llm']]
    assert result.report['rejected'] == []


@pytest.mark.parametrize('topic', ['/a', None])
def test_one_slow_node_is_one_fault_whichever_of_its_topics_is_named(review, topic):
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
    result = review(slow, [submit(
        cause('slow_publisher', '/talker', explains=['M4', 'M5'], **where))], manifest=manifest)

    assert blamed_by(result) == [['rules', 'llm']]


@pytest.mark.parametrize('topic, blame', [('/x', ['rules', 'llm']), (None, ['llm'])])
def test_a_remap_agrees_if_its_topic_is_one_that_fits(review, topic, blame):
    # /listener may want either /x or /y instead of /chatter.
    several = recording(
        nodes=['/listener', '/one', '/two'],
        endpoints=[SUBSCRIBER, endpoint('publisher', '/one', '/x'),
                   endpoint('publisher', '/two', '/y')])
    where = {'topic': topic} if topic else {}
    result = review(several, [submit(
        cause('wrong_remap', '/listener', explains=['M1'], **where))], manifest=None)

    assert result.report['rules_answer']['root_causes'][0]['topic'] is None
    assert blamed_by(result) == [blame]


WEAK = endpoint('publisher', '/talker', reliability='best_effort')
OTHER = endpoint('subscriber', '/other')
TWO_MISMATCHES = recording(
    nodes=['/listener', '/other', '/talker'], endpoints=[WEAK, SUBSCRIBER, OTHER],
    qos_pairs=[pair(WEAK, s, RELIABILITY) for s in (SUBSCRIBER, OTHER)])


def test_one_cause_agrees_with_every_pair_of_the_rules_that_it_explains(review):
    def claim(node, *ids):
        return cause('qos_mismatch', node, topic='/chatter', explains=list(ids))

    result = review(TWO_MISMATCHES, [submit(claim('/talker', 'M2', 'M3'))], manifest=None)
    assert len(result.report['rules_answer']['root_causes']) == 2
    assert blamed_by(result) == [['rules', 'llm']]
    assert result.report['rejected'] == []

    # Blaming /talker for one pair doesn't accept the other pair, which has another cause.
    partial = review(TWO_MISMATCHES, [submit(
        claim('/talker', 'M2'), cause('dead_node', '/other', explains=['M3']))], manifest=None)
    assert blamed_by(partial) == [['rules', 'llm'], ['llm']]
    assert [(r['cause_kept'], r['violations']) for r in partial.report['rejected']] == [
        (False, ['M3'])]


THREE_TOPICS = """\
nodes: [/talker]
topics:
  /a: {publishers: [/talker], min_rate_hz: 5}
  /b: {publishers: [/talker], min_rate_hz: 5}
  /c: {publishers: [/talker], min_rate_hz: 5}
"""


def three_topics(a, b):
    return recording(
        nodes=['/talker'],
        endpoints=[endpoint('publisher', '/talker', t) for t in ('/a', '/b', '/c')],
        topics={'/a': heard(a), '/b': heard(b), '/c': heard(10)})


def test_a_slow_publisher_of_several_topics_agrees_with_one_cause_for_each(review):
    result = review(three_topics(0, 0), [submit(
        cause('slow_publisher', '/talker', explains=['M5', 'M6']))], manifest=THREE_TOPICS)

    assert len(result.report['rules_answer']['root_causes']) == 2
    assert blamed_by(result) == [['rules', 'llm']]
    assert result.report['rejected'] == []
    advice = result.report['answer']['root_causes'][0]['advice']
    assert '/a' in advice and '/b' in advice


TWO_FRAMES = """\
nodes: [/talker]
frames:
  - {parent: world, child: left, publisher: /talker, max_age_s: 0.5}
  - {parent: world, child: right, publisher: /talker, max_age_s: 0.5}
"""


def test_stale_tf_of_several_frames_agrees_with_one_cause_for_each(review):
    old = recording(nodes=['/talker'], endpoints=[endpoint('publisher', '/talker', '/tf')],
                    topics={'/tf': transforms(10, 'left', 'right', stamp_age_s=2)})
    both = review(old, [submit(
        cause('stale_tf', '/talker', frame='left', explains=['M2', 'M3']))], manifest=TWO_FRAMES)

    assert len(both.report['rules_answer']['root_causes']) == 2
    assert blamed_by(both) == [['rules', 'llm']]
    assert both.report['rejected'] == []

    one = review(old, [submit(
        cause('stale_tf', '/talker', frame='left', explains=['M2']),
        unexplained=['M3'], unexplained_reason='x')], manifest=TWO_FRAMES)
    (rejected,) = one.report['rejected']
    assert rejected['cause']['frame'] == 'right'


def test_a_slow_publisher_of_a_healthy_topic_is_another_fault(review):
    result = review(three_topics(1, 1), [submit(cause(
        'slow_publisher', '/talker', topic='/c', explains=['M5', 'M6']))], manifest=THREE_TOPICS)

    assert blamed_by(result) == [['llm']]
    assert len(result.report['rejected']) == 1


def test_a_symptom_of_something_unexplained_that_becomes_a_cause_is_shown_as_rejected(review):
    # Nobody is known to publish /a, so the rules leave its silence unexplained.
    manifest = """\
nodes: [/filter]
topics:
  /a: {subscribers: [/filter], min_rate_hz: 5}
  /b: {publishers: [/filter], min_rate_hz: 5}
"""
    silent = recording(
        nodes=['/filter'], endpoints=[endpoint('subscriber', '/filter', '/a'),
                                      endpoint('publisher', '/filter', '/b')],
        topics={'/b': heard(0)})
    symptom, both = (cause('slow_publisher', '/filter', topic='/b', explains=ids)
                     for ids in (['M5'], ['M4', 'M5']))
    result = review(silent, [submit(symptom, unexplained=['M4'], unexplained_reason='x')],
                    manifest=manifest)

    assert result.report['rules_answer']['unexplained_violations'] == ['M4']
    (rejected,) = result.report['rejected']
    assert rejected['cause'] is None and rejected['violations'] == ['M5']
    assert ("rejected by the LLM\n  M5 is a symptom of what is unexplained\n"
            '     M5: downstream of M4 (') in result.out

    assert review(silent, [submit(both)], manifest=manifest).report['rejected'] == []


@pytest.mark.parametrize('claim', [
    {'fault_type': 'slow_publisher', 'node': '/talker', 'topic': '/chatter'},
    {'fault_type': 'dead_node', 'node': '/listener'}])
def test_another_fault_type_or_node_is_another_fault(review, claim):
    result = review(DEAD, [submit(cause(**claim, explains=['M1', 'M3', 'M5']))])

    assert blamed_by(result) == [['llm']]
    assert len(result.report['rejected']) == 1


# The measurements can't be overruled.

@pytest.mark.parametrize('bad, says', [
    (submit(cause('dead_node', '/talker', explains=['M1', 'M3'], evidence=['M5'])),
     'M5 is a violation, so it must be under explains of a root cause, even if it is evidence too, '
     'or under unexplained'),
    (submit(), 'M1, M3, M5 are violations, so each must be under explains'),
    (submit(cause('dead_node', '/talker', explains=['M1', 'M2', 'M3', 'M5'])),
     'M2 passed its check, so it is no violation'),
    (submit(cause('dead_node', '/talker', explains=['M1', 'M3', 'M5']),
            unexplained=['M4'], unexplained_reason='x'),
     'M4 passed its check, so it is no violation')])
def test_an_answer_that_changes_the_violations_gets_one_retry(review, bad, says):
    retried = review(DEAD, [bad], [AGREE])
    assert says in errors(retried)[0]
    assert blamed_by(retried) == [['rules', 'llm']]

    twice = review(DEAD, [bad], [bad])
    assert twice.report['llm']['stopped_because'] == 'invalid answer'
    assert twice.report['answer']['source'] == 'rules'


def test_what_passed_can_still_be_cited_as_evidence(review):
    result = review(DEAD, [submit(cause(
        'dead_node', '/talker', explains=['M1', 'M3', 'M5'], evidence=['M1', 'M2']))])

    assert errors(result) == [] and result.report['answer']['source'] == 'llm'


# When the LLM is asked.

@pytest.mark.parametrize('healthy, manifest', [
    (recording(), MANIFEST),
    # A check that could not be run is no violation.
    (recording(topics={'/chatter': {**heard(0), 'problem': 'no type'}}), MANIFEST),
    # Nor is an observation, such as that nobody subscribes to /chatter.
    (recording(endpoints=[PUBLISHER]), None)])
def test_without_a_violation_the_llm_is_not_asked(review, ollama, healthy, manifest):
    result = review(healthy, [submit()], manifest=manifest)

    assert ollama.requests == []
    assert result.report['answer']['outcome'].startswith('no fault found')
    assert result.report['answer']['source'] == 'rules'
    assert result.report['llm'] is None and result.transcript is None
    assert result.report['answer']['fallback_reason'] is None
    assert ('Answered by: the rules; the LLM was not asked, as there is no violation'
            in result.out)
    assert 'Asking' not in result.err


def test_a_suspected_finding_without_a_manifest_is_reviewed(review, ollama):
    result = review(DEAD, [submit(cause('dead_node', None, topic='/chatter', explains=['M1']))],
                    manifest=None)

    assert blamed_by(result) == [['rules', 'llm']]
    assert len(ollama.requests) == 1


# What it is told.

def test_it_gets_the_measurements_and_the_answer_of_the_rules(review, ask, ollama):
    ask(DEAD, [submit()])
    alone = ollama.requests[0]
    review(DEAD, [AGREE])
    hybrid = ollama.requests[0]

    # All but the user message is the same as for the LLM alone, and that message is extended.
    assert {**hybrid, 'messages': 0} == {**alone, 'messages': 0, 'options': hybrid['options']}
    assert hybrid['messages'][0] == alone['messages'][0]
    before, _, added = told(ollama).partition('\n\nThe rules of this tool')
    assert before == alone['messages'][1]['content']
    assert 'M1 (confirmed): /talker is not running\n' in added
    assert ('- dead_node, node: /talker (confirmed). Evidence: M1. Symptoms: M3, M5\n') in added
    assert 'M3: /talker is not running, so it has no endpoints\n' in added
    assert 'reliable' in added and 'may be wrong' in added


def test_values_that_no_rule_checks_are_not_handed_over(review, ollama):
    unused = endpoint('publisher', '/listener', '/unused')
    result = review(recording(nodes=['/listener'], endpoints=[SUBSCRIBER, unused]),
                    [submit(unexplained=['M1'], unexplained_reason='x')], manifest=None)

    assert any('/unused' in o['text'] for o in result.report['observations'])
    assert '/unused' not in told(ollama)
    assert 'Observations:\nnot listed here; look them up with the tools' in told(ollama)


def test_it_is_told_of_a_fault_that_the_rules_cannot_pin_down(review, ollama):
    weak = endpoint('publisher', '/talker', reliability='best_effort')
    review(recording(endpoints=[weak, SUBSCRIBER],
                     qos_pairs=[pair(weak, SUBSCRIBER, RELIABILITY)]),
           [submit(unexplained=['M2'], unexplained_reason='x')], manifest=None)
    assert '- qos_mismatch, node: /talker or /listener, topic: /chatter (' in told(ollama)

    review(DEAD, [submit(unexplained=['M1'], unexplained_reason='x')], manifest=None)
    assert '- dead_node, node: unknown, topic: /chatter (suspected)' in told(ollama)


# If the LLM fails, the rules' answer stands.

def check_fallback(result, reason):
    assert result.code == 0
    rules, answer = result.report['rules_answer'], result.report['answer']
    assert (answer['source'], answer['fallback_reason']) == ('rules', reason)
    for key in ('outcome', 'unexplained_violations'):
        assert answer[key] == rules[key]
    assert answer['root_causes'] == [
        {**c, 'blamed_by': ['rules']} for c in rules['root_causes']] != []
    assert result.report['rejected'] == []
    assert result.out.splitlines()[1] == f'Blamed by the rules only; {reason}'
    assert result.transcript[1]['role'] == 'system'


@pytest.mark.parametrize('turns, reason', [
    ([[LOOK]], 'the LLM hit its 12-turn limit'),
    ([[LOOK] * 30, [LOOK]], 'the LLM hit its limit of 30 tool calls'),
    ([{'content': 'It is fine.'}], 'the LLM replied twice without calling a tool'),
    ([{'done_reason': 'length', 'eval_count': 4096}],
     'a reply of the LLM was cut off after 4096 tokens'),
    ([{'done_reason': 'length'}],
     'the conversation with the LLM filled its context of 32768 tokens'),
    ([[submit()]], 'the LLM twice submitted an invalid diagnosis'),
    ([{'error': 'bad \x1b[31m\nrequest', 'status': 400}],
     'Ollama answered with an error: bad [31m request')])
def test_any_failure_falls_back_to_the_rules(review, turns, reason):
    result = review(DEAD, *turns)

    check_fallback(result, reason)
    assert result.out.startswith('Diagnosed: /talker is a dead node.\n')
    assert 'Evidence\n  M1 (confirmed): /talker is not running' in result.out
    assert 'LLM: qwen3.5:9b, turns: ' in result.out


def test_a_timeout_falls_back_to_the_rules(review, ollama, monkeypatch):
    monkeypatch.setattr(investigation, 'MAX_S', 0.2)
    ollama.delay_s = 1

    check_fallback(review(DEAD, [AGREE]), 'the LLM hit its 5-minute limit')


def test_without_a_server_the_rules_answer(run):
    result = run(DEAD, MANIFEST, '--variant', 'hybrid', '--ollama-url', 'http://127.0.0.1:9')

    reason = result.report['answer']['fallback_reason']
    check_fallback(result, reason)
    assert 'cannot use Ollama at http://127.0.0.1:9' in reason
    assert result.report['llm']['failed_by'] == 'server'


def test_a_fallback_without_a_cause_says_so(review):
    result = review(recording(nodes=['/listener'], endpoints=[SUBSCRIBER]), [LOOK],
                    manifest=UNLISTED)

    assert result.out.startswith(
        "I don't know: checks failed, but no known fault explains them.\n"
        'Answered by the rules only; the LLM hit its 12-turn limit\n')
