"""However the LLM or its server behaves, a diagnosis ends within its limits and says why."""
import time

import pytest

from conftest import MANIFEST, SUBSCRIBER, call, cause, causes, recording, submit
from fault_diagnosis import investigation

DEAD = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])
LOOK = [call('list_nodes')]
ANSWER = [submit(cause('dead_node', '/talker', explains=['M1']))]
INVALID = [submit(cause('dead_node', '/ghost', explains=['M1']))]
PROSE = {'content': '/talker is a dead node.'}
FOUND = [('dead_node', '/talker', None, 'confirmed')]


def check_failure(result, stopped, says, failed_by='model'):
    """Check that a run without an answer is printed and saved with its reason."""
    assert result.code == 0
    answer, llm = result.report['answer'], result.report['llm']
    assert (answer['outcome'], answer['root_causes'], answer['unexplained_violations'],
            answer['fallback_reason']) == ('no answer', [], [], None)
    assert (llm['stopped_because'], llm['failed_by']) == (stopped, failed_by)
    verdict, asked = result.out.splitlines()[:2]
    assert verdict.startswith('No answer: ') and says in verdict
    assert asked == 'Asked: the LLM'
    assert [m.get('role') for m in result.transcript[:3]] == [None, 'system', 'user']


def is_told_of_its_last_turn(request):
    last = request['messages'][-1]
    return last['role'] == 'user' and 'last turn' in last['content']


# Turns.

def test_only_a_submission_is_accepted_in_the_12th_turn(ask, ollama):
    result = ask(DEAD, LOOK)

    check_failure(result, 'turn limit', 'within 12 turns')
    assert [is_told_of_its_last_turn(r) for r in ollama.requests] == [False] * 11 + [True]
    assert all(r['tools'] == ollama.requests[0]['tools'] for r in ollama.requests)
    # The refused call is in the transcript, but was not carried out.
    assert result.report['llm']['turns'] == 12
    assert result.report['llm']['tool_calls'] == len(result.report['evidence']) == 11
    assert result.transcript[-1]['role'] == 'tool' and 'error' in result.transcript[-1]['content']


def test_a_submission_in_the_last_turn_is_accepted(ask):
    result = ask(DEAD, *[LOOK] * 11, ANSWER)

    assert causes(result) == FOUND
    assert result.report['llm']['failed_by'] is None


def test_a_call_before_the_submission_ends_the_last_turn(ask):
    check_failure(ask(DEAD, *[LOOK] * 11, LOOK + ANSWER), 'turn limit', 'within 12 turns')


def test_prose_in_the_last_turn_gets_no_reminder(ask, ollama):
    check_failure(ask(DEAD, *[LOOK] * 11, PROSE), 'turn limit', 'within 12 turns')
    assert len(ollama.requests) == 12


# Tool calls.

def test_after_30_calls_only_a_submission_is_accepted(ask, ollama):
    result = ask(DEAD, LOOK * 29, LOOK, LOOK)

    check_failure(result, 'tool call limit', 'within 30 tool calls')
    assert [is_told_of_its_last_turn(r) for r in ollama.requests] == [False, False, True]
    assert all(r['tools'] == ollama.requests[0]['tools'] for r in ollama.requests)
    assert len(result.report['evidence']) == 30


def test_calls_beyond_30_in_one_turn_are_refused_and_an_answer_is_still_accepted(ask, ollama):
    result = ask(DEAD, LOOK * 33, ANSWER)

    assert causes(result) == FOUND
    assert len(result.report['evidence']) == 30
    assert result.report['llm']['tool_calls'] == 31
    assert [set(r) for r in ollama.results()[30:]] == [{'error'}] * 3


def test_a_submission_after_30_calls_in_the_same_turn_is_accepted(ask):
    assert causes(ask(DEAD, LOOK * 30 + ANSWER)) == FOUND


@pytest.mark.parametrize('bad', [
    call('shell', command='ls'), call('get_node'), call('get_node', node=['/talker']),
    {'function': {'name': 'get_node', 'arguments': '/talker'}},
])
def test_a_bad_call_gets_an_error_and_uses_a_call(ask, ollama, bad):
    result = ask(DEAD, [bad] * 30, ANSWER)

    assert causes(result) == FOUND
    assert [set(r) for r in ollama.results()] == [{'error'}] * 30
    assert is_told_of_its_last_turn(ollama.requests[1])


# Replies without a call.

@pytest.mark.parametrize('reply', [PROSE, {'content': ''}])
def test_a_reply_without_a_call_gets_one_reminder(ask, ollama, reply):
    result = ask(DEAD, reply, ANSWER)

    assert causes(result) == FOUND
    assert 'submit_diagnosis' in ollama.requests[1]['messages'][-1]['content']


@pytest.mark.parametrize('reply', [PROSE, {'content': ''}])
def test_a_second_reply_without_a_call_ends_the_run(ask, ollama, reply):
    # They need not follow each other.
    result = ask(DEAD, reply, LOOK, reply)

    check_failure(result, 'no tool call', 'twice')
    assert len(ollama.requests) == 3


# Invalid answers.

def test_a_second_invalid_answer_ends_the_run(ask, ollama):
    result = ask(DEAD, INVALID, LOOK, INVALID)

    check_failure(result, 'invalid answer', 'twice')
    assert "no node '/ghost'" in ollama.results()[0]['error']
    assert "no node '/ghost'" in result.report['llm']['error']
    assert len(ollama.requests) == 3


def test_the_retry_of_an_answer_is_separate_from_the_reminder(ask):
    assert causes(ask(DEAD, PROSE, INVALID, ANSWER)) == FOUND
    assert causes(ask(DEAD, INVALID, PROSE, ANSWER)) == FOUND


def test_invalid_answers_in_one_turn_are_one_as_neither_error_was_shown(ask):
    assert causes(ask(DEAD, INVALID * 2, ANSWER)) == FOUND


@pytest.mark.parametrize('before', [[LOOK] * 11, [LOOK * 30]])
def test_an_answer_can_be_retried_after_the_last_turn(ask, ollama, before):
    result = ask(DEAD, *before, INVALID, ANSWER)

    assert causes(result) == FOUND
    assert len(ollama.requests) == len(before) + 2


@pytest.mark.parametrize('reply, stopped, says', [
    (INVALID, 'invalid answer', 'twice'), (LOOK, 'turn limit', '12 turns'),
    (PROSE, 'turn limit', '12 turns')])
def test_nothing_else_is_accepted_after_the_last_turn(ask, ollama, reply, stopped, says):
    check_failure(ask(DEAD, *[LOOK] * 11, INVALID, reply), stopped, says)
    assert len(ollama.requests) == 13


def test_an_answer_that_was_retried_before_is_not_retried_after_the_last_turn(ask, ollama):
    check_failure(ask(DEAD, INVALID, *[LOOK] * 10, INVALID), 'invalid answer', 'twice')
    assert len(ollama.requests) == 12


# Output, context and time.

def test_a_reply_cut_off_at_the_output_limit_ends_the_run(ask, ollama):
    result = ask(DEAD, LOOK, {
        'content': 'word word', 'done_reason': 'length', 'eval_count': 4096})

    check_failure(result, 'output limit', '4096 tokens')
    assert ollama.requests[0]['options']['num_predict'] == 4096
    assert result.transcript[-1]['content'] == 'word word'
    assert result.report['llm']['output_tokens'] == 10 + 4096


def test_a_submission_that_was_cut_off_is_not_read(ask):
    result = ask(DEAD, {'tool_calls': ANSWER, 'done_reason': 'length', 'eval_count': 4096})

    check_failure(result, 'output limit', '4096 tokens')


def test_a_reply_that_fills_the_context_ends_the_run(ask):
    result = ask(DEAD, LOOK, {'content': 'word', 'done_reason': 'length'})

    check_failure(result, 'context limit', 'context')
    assert result.transcript[-1]['content'] == 'word'


@pytest.mark.parametrize('error', [
    # From Ollama 0.30.11, and from its other engine.
    '{"error":{"code":400,"message":"request (5012 tokens) exceeds the available context size '
    '(2048 tokens), try increasing it","type":"exceed_context_size_error"}}',
    'the input length exceeds the context length'])
def test_a_conversation_that_outgrows_the_context_ends_the_run(ask, ollama, error):
    result = ask(DEAD, LOOK, {'error': error, 'status': 400})

    check_failure(result, 'context limit', 'context')
    assert len(ollama.requests) == 2
    assert result.transcript[-1]['role'] == 'tool'


def test_it_gives_up_when_the_time_is_over(ask, ollama, monkeypatch):
    assert investigation.MAX_S == 300
    monkeypatch.setattr(investigation, 'MAX_S', 0.2)
    ollama.delay_s = 1
    start = time.monotonic()

    check_failure(ask(DEAD, ANSWER), 'time limit', 'the LLM submitted no diagnosis within')
    assert time.monotonic() - start < 0.9


def test_a_server_that_keeps_sending_does_not_extend_the_time(ask, monkeypatch):
    monkeypatch.setattr(investigation, 'MAX_S', 0.3)
    start = time.monotonic()

    check_failure(ask(DEAD, {'trickle': True}), 'time limit', 'no diagnosis within')
    assert time.monotonic() - start < 1.5


# The server.

BUSY = {'error': 'too many requests', 'status': 429}
BROKEN = {'error': 'the runner crashed', 'status': 500}


@pytest.mark.parametrize('failure', [
    BUSY, BROKEN, {'hang_up': True}, {'body': 'x'}, {'body': {'message': {'tool_calls': 'x'}}},
    {'tool_calls': [call(['x'])]}, {'cut_error': True}, {'body': []}])
def test_a_server_error_is_retried_at_most_twice(ask, ollama, failure):
    recovered = ask(DEAD, failure, failure, ANSWER)
    assert causes(recovered) == FOUND
    assert recovered.report['llm']['turns'] == 1
    assert len(recovered.report['llm']['server_errors']) == 2

    result = ask(DEAD, LOOK, failure)
    check_failure(result, 'server error', result.report['llm']['error'], failed_by='server')
    assert len(ollama.requests) == 1 + 3
    assert len(result.report['evidence']) == 1
    assert result.transcript[-1]['role'] == 'tool'


def test_the_message_of_the_server_is_printed(ask):
    check_failure(ask(DEAD, BUSY), 'server error', 'too many requests', failed_by='server')


def test_a_request_that_the_server_rejects_is_not_retried(ask, ollama):
    result = ask(DEAD, {'error': 'model not found', 'status': 404})

    check_failure(result, 'server error', 'model not found', failed_by='server')
    assert len(ollama.requests) == 1


def test_a_server_error_is_not_retried_beyond_the_time_limit(ask, ollama, monkeypatch):
    monkeypatch.setattr(investigation, 'MAX_S', 20)
    monkeypatch.setattr(investigation, 'RETRY_WAITS_S', (30, 30))
    start = time.monotonic()

    check_failure(ask(DEAD, BROKEN), 'server error', 'the runner crashed', failed_by='server')
    assert len(ollama.requests) == 1
    assert time.monotonic() - start < 5


def test_without_a_server_it_quickly_reports_no_answer(run):
    start = time.monotonic()
    result = run(DEAD, MANIFEST, '--variant', 'LLM-only', '--seed', '7',
                 '--ollama-url', 'http://127.0.0.1:9')

    check_failure(result, 'server error', 'http://127.0.0.1:9', failed_by='server')
    # `run` doesn't shorten the waits between retries, so there was none.
    assert time.monotonic() - start < 0.9
    llm = result.report['llm']
    assert (llm['model'], llm['seed'], llm['build'], llm['turns']) == ('qwen3.5:9b', 7, None, 0)
    assert 'M1' in {m['id'] for m in result.report['measurements']}


def test_a_server_that_never_answers_is_not_waited_for_long(ask, ollama, monkeypatch):
    monkeypatch.setattr('fault_diagnosis.ollama.SETUP_TIMEOUT_S', 0.1)
    ollama.setup_delay_s = 1
    start = time.monotonic()

    check_failure(ask(DEAD, ANSWER), 'server error', 'did not answer', failed_by='server')
    assert time.monotonic() - start < 0.9


@pytest.mark.parametrize('count', [None, 'x'])
def test_a_missing_token_count_does_not_matter(ask, count):
    assert causes(ask(DEAD, {'tool_calls': ANSWER, 'eval_count': count})) == FOUND


def test_an_error_that_cannot_be_printed_is_cleaned(ask):
    result = ask(DEAD, {'error': 'bad \ud800\x1b[31m\nend', 'status': 400})

    check_failure(result, 'server error', 'bad [31m end', failed_by='server')
    result.out.encode()


def test_a_server_that_fails_at_first_is_asked_again(ask, ollama):
    ollama.setup_errors = 1
    result = ask(DEAD, ANSWER)

    assert causes(result) == FOUND
    assert result.report['llm']['build'] == ollama.build


def test_a_model_found_unusable_only_when_asked_gives_no_answer(ask, ollama):
    ollama.setup_errors = 1
    ollama.build = 'f' * 64

    check_failure(ask(DEAD, ANSWER), 'server error', 'ffffffffffff', failed_by='server')
