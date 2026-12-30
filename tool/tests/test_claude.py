"""Claude through Anthropic's API, here with a script in place of the model."""
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from conftest import MANIFEST, SUBSCRIBER, cause, causes, recording
from fault_diagnosis import investigation

DEAD = recording(nodes=['/listener'], endpoints=[SUBSCRIBER])
FOUND = [('dead_node', '/talker', None, 'confirmed')]
KEY = 'sk-ant-secret-0123456789'
OPUS = ('--model', 'claude-opus-5-6')


def use(name, id='toolu_1', **arguments):
    return {'type': 'tool_use', 'id': id, 'name': name, 'input': arguments}


THOUGHT = {'type': 'thinking', 'thinking': 'Who is absent?', 'signature': 'c2lnbmVk'}
LOOK = [THOUGHT, use('list_nodes')]
ANSWER = [use('submit_diagnosis', root_causes=[
    cause('dead_node', '/talker', explains=['M1', 'M3', 'M5'], evidence=['M1'])], unexplained=[])]


def usage(input=100, output=10, read=0, write=0, thinking=0):
    return {'input_tokens': input, 'output_tokens': output, 'cache_read_input_tokens': read,
            'cache_creation_input_tokens': write,
            'output_tokens_details': {'thinking_tokens': thinking}}


def reply(content, stop_reason='tool_use', **tokens):
    return {'content': content, 'stop_reason': stop_reason, 'usage': usage(**tokens)}


def refuse(status, message, **headers):
    return {'status': status, 'headers': headers,
            'body': {'type': 'error', 'error': {'type': 'some_error', 'message': message}}}


class ScriptedAnthropic:
    def __init__(self):
        self.script = []
        self.requests = []
        self.headers = []
        self.delay_s = 0
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                assert self.path == '/v1/messages'
                fake.requests.append(body)
                fake.headers.append(self.headers)
                time.sleep(fake.delay_s)
                # The last reply repeats for ever.
                turn = fake.script[min(len(fake.requests), len(fake.script)) - 1]
                if turn.get('hang_up'):
                    return
                answer = turn.get('body', {
                    'id': 'msg_1', 'type': 'message', 'role': 'assistant', 'model': body['model'],
                    'stop_sequence': None, **turn})
                try:
                    self.send_response(turn.get('status', 200))
                    self.send_header('Content-Type', 'application/json')
                    for name, value in turn.get('headers', {}).items():
                        self.send_header(name.replace('_', '-'), value)
                    self.end_headers()
                    self.wfile.write(json.dumps(answer).encode())
                except OSError:
                    pass  # The tool stopped waiting.

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_port}'
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()


@pytest.fixture
def api(monkeypatch):
    fake = ScriptedAnthropic()
    monkeypatch.setenv('ANTHROPIC_API_KEY', KEY)
    monkeypatch.setenv('ANTHROPIC_BASE_URL', fake.url)
    monkeypatch.setattr(investigation, 'RETRY_WAITS_S', (0, 0))
    yield fake
    fake.server.shutdown()
    fake.server.server_close()


@pytest.fixture
def ask(run, api):
    """Diagnose with scripted turns. Each is a list of content blocks, or a whole reply."""
    def ask(*turns, options=(), variant='LLM-only', model=OPUS):
        api.requests.clear()
        api.script = [reply(turn) if isinstance(turn, list) else turn for turn in turns]
        return run(DEAD, MANIFEST, '--variant', variant, *model, *options)
    return ask


def check_no_answer(result, stopped, says, failed_by):
    assert result.code == 0 and result.report['answer']['outcome'] == 'no answer'
    llm = result.report['llm']
    assert (llm['stopped_because'], llm['failed_by']) == (stopped, failed_by)
    assert says in result.out.splitlines()[0]


# A whole diagnosis.

def test_it_looks_something_up_and_diagnoses(ask, api):
    result = ask(LOOK, ANSWER)

    assert causes(result) == FOUND
    first, second = api.requests
    assert first['model'] == 'claude-opus-5-6' and first['max_tokens'] == 16000
    assert first['output_config'] == {'effort': 'high'}
    assert not {'temperature', 'top_p', 'top_k', 'seed', 'fallbacks'} & set(first)
    assert api.headers[0]['anthropic-version'] == '2026-10-21'
    # Nothing that was sent before may change, or the cache and the thinking are lost.
    for part in ('system', 'tools', 'thinking'):
        assert first[part] == second[part]
    assert second['messages'][:2] == [*first['messages'], {'role': 'assistant', 'content': LOOK}]
    (returned,) = second['messages'][2]['content']
    assert (returned['type'], returned['tool_use_id']) == ('tool_result', 'toolu_1')
    assert json.loads(returned['content'])['id'] == 'E1'


def test_it_gets_the_same_prompt_and_tools_as_the_local_model(ask, api, run, ollama):
    ask(ANSWER)
    ollama.script = [{'content': ''}]
    run(DEAD, MANIFEST, '--variant', 'LLM-only', '--ollama-url', ollama.url)

    request, local = api.requests[0], ollama.requests[0]
    assert [request['system'][0]['text'], request['messages'][0]['content'][0]['text']] == [
        m['content'] for m in local['messages'][:2]]
    assert [(t['name'], t['description'], t['input_schema']) for t in request['tools']] == [
        (f['name'], f['description'], f['parameters'])
        for f in (t['function'] for t in local['tools'])]


def test_the_prompt_and_the_conversation_are_cached(ask, api):
    ask(ANSWER)

    assert api.requests[0]['cache_control'] == {'type': 'ephemeral'}
    assert api.requests[0]['system'][0]['cache_control'] == {'type': 'ephemeral'}


def test_results_of_several_calls_and_a_reminder_are_one_message(ask, api):
    ask([use('list_nodes', f'toolu_{i}') for i in range(30)], ANSWER)

    *results, advice = api.requests[1]['messages'][-1]['content']
    assert [r['tool_use_id'] for r in results] == [f'toolu_{i}' for i in range(30)]
    assert advice['type'] == 'text' and 'last turn' in advice['text']


def test_a_reply_without_a_call_gets_a_reminder(ask, api):
    result = ask(reply([{'type': 'text', 'text': 'Dead.'}], 'end_turn'), ANSWER)
    assert causes(result) == FOUND

    # The API accepts no empty message.
    assert causes(ask(reply([], 'end_turn'), ANSWER)) == FOUND
    assert all(m['content'] for m in api.requests[1]['messages'])


def test_the_hybrid_can_use_it(ask):
    result = ask(LOOK, ANSWER, variant='hybrid')

    assert causes(result) == FOUND
    assert result.report['answer']['source'] == 'llm'


def test_what_it_ran_with_is_saved(ask):
    llm = ask(ANSWER).report['llm']

    assert (llm['provider'], llm['provider_version'], llm['model']) == (
        'anthropic', '2026-10-21', 'claude-opus-5-6')
    assert llm['seed'] is None and llm['settings']['temperature'] is None
    assert llm['settings']['effort'] == 'high'
    assert llm['max_output_tokens'] == 16000


def test_effort_and_sonnet_can_be_selected(ask, api):
    result = ask(ANSWER, model=('--model', 'claude-sonnet-5-6'), options=['--effort', 'medium'])

    assert api.requests[0]['model'] == result.report['llm']['model'] == 'claude-sonnet-5-6'
    assert api.requests[0]['output_config'] == {'effort': 'medium'}
    assert result.report['llm']['settings']['effort'] == 'medium'


@pytest.mark.parametrize('options, says', [
    ([*OPUS, '--seed', '7'], 'seed'),
    (['--model', 'claude-opus-9'], 'claude-sonnet-5-6'),
    (['--effort', 'medium'], '--effort'),
    (['--max-dollars', '1'], '--max-dollars'),
])
def test_options_that_the_model_does_not_have_are_errors(run, api, options, says):
    result = run(DEAD, MANIFEST, '--variant', 'LLM-only', *options)

    assert result.code == 2 and says in result.err and result.report is None


# Cost.

def test_the_cost_counts_cached_tokens_at_their_own_prices(ask):
    result = ask(reply(LOOK, input=1000, write=20_000, output=2000),
                 reply(ANSWER, input=500, read=10_000, write=2000, output=1000))

    llm = result.report['llm']
    assert (llm['input_tokens'], llm['output_tokens'], llm['tokens']) == (33_500, 3000, 36_500)
    assert (llm['cached_tokens'], llm['cache_write_tokens']) == (10_000, 22_000)
    # Per million: $4 input, $5 cache write, $0.20 cache read, $20 output.
    # 0.006 + 0.11 + 0.002 + 0.06
    assert llm['dollars'] == pytest.approx(0.178)
    assert 'tokens: 36500, time: ' in result.out and 'cost: $0.1780' in result.out


def test_sonnet_has_its_own_prices(ask):
    llm = ask(reply(ANSWER, input=1000, read=10_000, write=2000, output=1000),
              model=('--model', 'claude-sonnet-5-6')).report['llm']

    # Per million: $2 input, $2.50 cache write, $0.10 cache read, $10 output.
    assert llm['dollars'] == pytest.approx(0.002 + 0.005 + 0.001 + 0.01)


def test_a_local_model_costs_nothing_to_report(run, ollama):
    ollama.script = [{'content': ''}]
    result = run(DEAD, MANIFEST, '--variant', 'LLM-only', '--ollama-url', ollama.url)

    assert result.report['llm']['dollars'] is None and 'cost' not in result.out


def test_it_stops_before_a_request_that_could_pass_the_cap(ask, api):
    # The first reply costs $0.20. The next could cost over $0.32, for its output alone.
    turns = reply(LOOK, output=10_000), reply(ANSWER)
    result = ask(*turns, options=['--max-dollars', '0.50'])

    check_no_answer(result, 'spending cap', '$0.50', 'cap')
    assert len(api.requests) == 1
    assert result.report['llm']['dollars'] == pytest.approx(0.2004)
    assert causes(ask(*turns, options=['--max-dollars', '1'])) == FOUND


def test_a_cap_below_one_request_sends_nothing(ask, api):
    result = ask(ANSWER, options=['--max-dollars', '0.30'], variant='hybrid')

    assert api.requests == []
    assert '$0.30' in result.report['answer']['fallback_reason']
    assert result.report['llm']['dollars'] == 0


def test_a_request_that_broke_off_may_have_cost_something(ask, api):
    # Two such requests fit under this cap, but not a third.
    result = ask({'hang_up': True}, options=['--max-dollars', '1'])

    check_no_answer(result, 'spending cap', '$1.00', 'cap')
    assert len(api.requests) == 2
    # Each could have cost $0.32 for its output, and something for its input.
    assert 0.64 < result.report['llm']['dollars_at_risk'] < 1


def test_the_report_says_that_a_request_without_a_reply_may_have_cost_more(ask, api, monkeypatch):
    assert ask(ANSWER).report['llm']['dollars_at_risk'] == 0
    assert ask(refuse(400, 'no')).report['llm']['dollars_at_risk'] == 0

    monkeypatch.setattr(investigation, 'MAX_S', 0.3)
    api.delay_s = 1
    result = ask(ANSWER)
    llm = result.report['llm']
    assert llm['dollars'] == 0 and 0.32 < llm['dollars_at_risk'] < 0.5
    assert f'cost: $0.0000 to ${llm["dollars_at_risk"]:.4f}' in result.out


@pytest.mark.parametrize('cap', ['0', '-1', 'nan', 'x'])
def test_a_cap_is_a_positive_number(ask, cap):
    with pytest.raises(SystemExit):
        ask(ANSWER, options=['--max-dollars', cap])


# Limits.

@pytest.mark.parametrize('turn, stopped, says', [
    (reply(ANSWER, 'max_tokens', output=16_000), 'output limit', '16000 tokens'),
    (reply(ANSWER, 'refusal'), 'refusal', 'refused'),
    (reply(ANSWER, 'model_context_window_exceeded'), 'context limit', '32768 tokens'),
    # Its context is as long as the local model's.
    (reply(ANSWER, input=2000, read=30_000, output=1000), 'context limit', '32768 tokens')])
def test_a_reply_that_is_not_complete_ends_the_run(ask, turn, stopped, says):
    result = ask(turn)

    check_no_answer(result, stopped, says, 'model')
    assert result.report['llm']['dollars'] > 0


def test_thinking_takes_no_room_in_the_context(ask):
    # The local model doesn't think, so its context holds only the rest.
    result = ask(reply(LOOK, input=20_000, output=12_000, thinking=11_000),
                 reply(ANSWER, input=33_000, output=9000, thinking=8000))

    assert causes(result) == FOUND


def test_it_gives_up_when_the_time_is_over(ask, api, monkeypatch):
    monkeypatch.setattr(investigation, 'MAX_S', 0.3)
    api.delay_s = 1

    check_no_answer(ask(ANSWER), 'time limit', 'within', 'model')


# The server.

@pytest.mark.parametrize('failure', [
    refuse(429, 'slow down'), refuse(529, 'overloaded'), refuse(500, 'oops'), {'hang_up': True},
    {'body': 'x'}, {'body': {'content': None}}])
def test_a_server_error_is_retried_at_most_twice(ask, api, failure):
    recovered = ask(failure, failure, ANSWER)
    assert causes(recovered) == FOUND
    assert len(recovered.report['llm']['server_errors']) == 2

    check_no_answer(ask(LOOK, failure), 'server error', 'Anthropic', 'server')
    assert len(api.requests) == 1 + 3


def test_a_rate_limit_says_how_long_to_wait(ask, api, monkeypatch):
    waits = []
    monkeypatch.setattr(investigation, 'time', SimpleNamespace(
        monotonic=time.monotonic, sleep=waits.append))

    assert causes(ask(refuse(429, 'slow down', retry_after='20'), ANSWER)) == FOUND
    assert waits == [20]

    # This is longer than the diagnosis may take.
    check_no_answer(ask(refuse(429, 'slow down', retry_after='900')),
                    'server error', 'slow down', 'server')
    assert len(api.requests) == 1


def test_a_request_that_is_rejected_is_not_retried(ask, api):
    check_no_answer(ask(refuse(400, 'no credit')), 'server error', 'no credit', 'server')
    assert len(api.requests) == 1


@pytest.mark.parametrize('variant', ['LLM-only', 'hybrid'])
def test_an_unreachable_server_is_not_asked_again(ask, monkeypatch, variant):
    monkeypatch.setenv('ANTHROPIC_BASE_URL', 'http://127.0.0.1:9')
    result = ask(ANSWER, variant=variant)

    llm = result.report['llm']
    assert result.code == 0 and 'cannot reach Anthropic' in llm['error']
    assert (llm['server_errors'], llm['failed_by'], llm['dollars']) == ([], 'server', 0)
    if variant == 'hybrid':
        assert result.report['answer']['fallback_reason'] == llm['error']


@pytest.mark.parametrize('url', ['localhost:9', 'ftp://localhost'])
def test_a_url_that_cannot_be_used_costs_nothing_and_is_not_retried(ask, monkeypatch, url):
    monkeypatch.setenv('ANTHROPIC_BASE_URL', url)
    result = ask(ANSWER)

    check_no_answer(result, 'server error', 'cannot reach Anthropic', 'server')
    llm = result.report['llm']
    assert (llm['server_errors'], llm['dollars_at_risk']) == ([], 0)


def test_text_that_is_not_valid_unicode_is_still_sent(run, api):
    api.script = [reply([use('get_parameters', node='/listener')]), reply(ANSWER)]
    dead = {**DEAD, 'parameters': {'/listener': {'name': {'value': 'a\ud800', 'description': ''}}}}

    assert causes(run(dead, MANIFEST, '--variant', 'LLM-only', *OPUS)) == FOUND
    assert 'a?' in api.requests[1]['messages'][-1]['content'][0]['content']


# The key.

@pytest.mark.parametrize('key', [None, '', ' '])
def test_without_a_key_the_llm_alone_is_an_error(ask, api, monkeypatch, key):
    monkeypatch.delenv('ANTHROPIC_API_KEY')
    if key is not None:
        monkeypatch.setenv('ANTHROPIC_API_KEY', key)
    result = ask(ANSWER)

    assert result.code == 2 and 'ANTHROPIC_API_KEY' in result.err
    assert result.report is None and api.requests == []


def test_without_a_key_the_hybrid_falls_back_to_the_rules(ask, api, monkeypatch):
    monkeypatch.delenv('ANTHROPIC_API_KEY')
    result = ask(ANSWER, variant='hybrid')

    assert result.code == 0 and causes(result) == FOUND and api.requests == []
    assert result.report['answer']['source'] == 'rules'
    assert 'ANTHROPIC_API_KEY' in result.report['answer']['fallback_reason']
    assert result.out.splitlines()[1].startswith('Blamed by the rules only; ')


def test_a_malformed_key_is_not_repeated(ask, api, monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'sk-ant\nsecret')
    result = ask(ANSWER)

    assert result.code == 2 and 'ANTHROPIC_API_KEY' in result.err
    assert 'secret' not in result.err


@pytest.mark.parametrize('turns', [
    (LOOK, ANSWER), (refuse(401, f'invalid key {KEY}'),), (refuse(500, f'bad {KEY}'),)])
def test_the_key_is_sent_but_never_shown(ask, api, tmp_path, monkeypatch, turns):
    result = ask(*turns)

    assert KEY in str(api.headers[0])
    shown = result.out + result.err + ''.join(
        path.read_text() for path in tmp_path.rglob('*') if path.is_file())
    assert 'claude-opus-5-6' in shown and KEY not in shown


def test_the_local_model_is_the_default(run, api, ollama):
    ollama.script = [{'content': ''}]
    run(DEAD, MANIFEST, '--variant', 'LLM-only', '--ollama-url', ollama.url)

    assert ollama.requests and api.requests == []
