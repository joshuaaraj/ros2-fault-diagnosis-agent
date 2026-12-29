"""Reaches a local model through Ollama's native API."""
import http.client
import json
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from fault_diagnosis.files import InputError
from fault_diagnosis.llm import (
    CONTEXT_LIMIT, CONTEXT_TOKENS, MAX_OUTPUT_TOKENS, OUTPUT_LIMIT, LLMContextFull, LLMError,
    LLMServerError, LLMTimeout, Reply)

DEFAULT_MODEL = 'qwen3.5:9b'
DEFAULT_URL = 'http://localhost:11434'

# A name such as qwen3.5:9b can later stand for other weights, so results made with it are only
# comparable if the build is the same.
PINNED_BUILDS = {
    'qwen3.5:9b': '56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90',
}

# What differs from the settings that a model ships with. A model may ship with a presence penalty,
# which would punish it for repeating the names and IDs that it has to cite.
OPTIONS = {
    'num_ctx': CONTEXT_TOKENS, 'num_predict': MAX_OUTPUT_TOKENS, 'presence_penalty': 0}
THINK = False

# For each request that checks the model. None of them loads it.
SETUP_TIMEOUT_S = 5

# How Ollama's two engines say that a conversation is longer than the context.
TOO_LONG = ('exceed_context_size_error', 'exceeds the context length')


class Ollama:
    """An LLM, as llm.py describes it."""

    def __init__(self, model, seed, url=DEFAULT_URL):
        """
        Raise InputError if the model can't be used.

        A server that can't be reached is no error yet: `chat` tries again.
        """
        if not url.startswith(('http://', 'https://')):
            raise InputError(f'the URL of Ollama must start with http:// or https://, not {url}')
        try:
            urllib.parse.urlsplit(url).port
        except ValueError as error:
            raise InputError(f'the URL of Ollama is wrong: {error}') from error
        self._url = url.rstrip('/')
        self._seed = seed
        self._model = model if ':' in model else f'{model}:latest'
        self._ready = False
        self.identity = {
            'provider': 'ollama',
            'provider_version': None,
            'model': self._model,
            'build': None,
            'seed': seed,
            'settings': {**OPTIONS, 'think': THINK},
        }
        try:
            self._set_up(SETUP_TIMEOUT_S)
        except LLMError:
            pass

    def _set_up(self, timeout_s):
        """Check the model. Raise InputError if it can't be used, or LLMError if nobody answers."""
        try:
            version = self._send('/api/version', None, timeout_s)['version']
            builds = {m['name']: m['digest']
                      for m in self._send('/api/tags', None, timeout_s)['models']}
            if self._model not in builds:
                raise InputError(f'Ollama has no model {self._model}; get it with '
                                 f'"ollama pull {self._model}"')
            shown = self._send('/api/show', {'model': self._model}, timeout_s)
        except LLMTimeout as error:
            # This is not the time that the LLM gets for its diagnosis.
            raise LLMError(str(error)) from error
        except (AttributeError, KeyError, TypeError) as error:
            raise InputError(f'{self._url} does not answer like Ollama') from error
        self._check_build(builds[self._model])
        if 'tools' not in shown.get('capabilities', ()):
            raise InputError(f'{self._model} cannot call tools, so it cannot diagnose')
        self.identity |= {
            'provider_version': version,
            'build': builds[self._model],
            'settings': {**_shipped(shown.get('parameters') or ''), **OPTIONS, 'think': THINK},
        }
        self._ready = True

    def _check_build(self, build):
        pinned = PINNED_BUILDS.get(self._model, build)
        if build != pinned:
            raise InputError(
                f'{self._model} is build {build[:12]}, but this tool is made for {pinned[:12]}. '
                f'Update it with "ollama pull {self._model}". To use this build anyway, copy it to '
                'another name with "ollama cp" and choose that with --model')

    def chat(self, messages, tools, timeout_s):
        end = time.monotonic() + timeout_s
        if not self._ready:
            try:
                self._set_up(min(SETUP_TIMEOUT_S, timeout_s))
            except InputError as error:
                raise LLMError(str(error)) from error
        response = self._send('/api/chat', {
            'model': self._model,
            'messages': [_to_ollama(m) for m in messages],
            'tools': [{'type': 'function', 'function': tool} for tool in tools],
            'options': {**OPTIONS, 'seed': self._seed},
            'think': THINK,
            'stream': False,
            # Fail if the conversation doesn't fit, instead of leaving out its older part.
            'truncate': False,
            'shift': False,
        }, max(end - time.monotonic(), 0.001))
        try:
            message = _from_ollama(response['message'])
            output_tokens = _count(response, 'eval_count')
            cut_off = None
            if response.get('done_reason') == 'length':
                # Ollama gives the same reason for both limits.
                cut_off = OUTPUT_LIMIT if output_tokens >= MAX_OUTPUT_TOKENS else CONTEXT_LIMIT
            return Reply(
                message, _count(response, 'prompt_eval_count'), output_tokens, cut_off)
        except (KeyError, TypeError, AttributeError) as error:
            raise LLMServerError('Ollama sent a reply that is not a chat message') from error

    def _send(self, path, body, timeout_s):
        """Return the server's answer, or raise LLMError, at the latest after `timeout_s`."""
        # The timeout of a socket starts again with every byte, so a slow answer could take for
        # ever. A thread can be left behind instead.
        done = queue.SimpleQueue()

        def work():
            try:
                done.put((self._request(path, body, timeout_s), None))
            except Exception as error:  # Raised again below.
                done.put((None, error))

        threading.Thread(target=work, daemon=True).start()
        try:
            answer, error = done.get(timeout=timeout_s)
        except queue.Empty:
            raise _timeout(timeout_s) from None
        if error:
            raise error
        return answer

    def _request(self, path, body, timeout_s):
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(
                self._url + path, data, {'Content-Type': 'application/json'})
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            text = str(_error_text(error))
            if any(sign in text for sign in TOO_LONG):
                kind = LLMContextFull
            elif error.code == 429 or error.code >= 500:
                kind = LLMServerError
            else:
                kind = LLMError
            raise kind(f'Ollama answered with an error: {text}') from error
        except (OSError, http.client.HTTPException, ValueError, RecursionError) as error:
            reason = getattr(error, 'reason', error)
            if isinstance(reason, TimeoutError):
                raise _timeout(timeout_s) from error
            # A URLError means that the request was never sent. Trying again won't help then,
            # unless the connection was there but broke.
            unreachable = (isinstance(error, urllib.error.URLError)
                           and not isinstance(reason, (ConnectionResetError, BrokenPipeError)))
            kind = LLMError if unreachable else LLMServerError
            raise kind(f'cannot use Ollama at {self._url}: {error}') from error


def _timeout(timeout_s):
    return LLMTimeout(f'Ollama did not answer within {timeout_s:.0f} s')


def _count(response, key):
    """Return a number of tokens, or 0 if the server doesn't give it."""
    count = response.get(key)
    return count if isinstance(count, int) else 0


def _error_text(error):
    try:
        return json.load(error)['error']
    except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError):
        return str(error)


def _shipped(parameters):
    """Parse the settings that a model ships with: a name and a value on each line."""
    settings = {}
    for line in parameters.splitlines():
        name, _, value = line.strip().partition(' ')
        try:
            settings[name] = json.loads(value)
        except ValueError:
            settings[name] = value.strip()
    return settings


def _to_ollama(message):
    if message['role'] == 'assistant':
        return {**message, 'tool_calls': [
            {**({'id': c['id']} if c['id'] else {}),
             'function': {'name': c['name'], 'arguments': c['arguments']}}
            for c in message['tool_calls']]}
    if message['role'] == 'tool':
        return {'role': 'tool', 'tool_name': message['name'], 'content': message['content'],
                **({'tool_call_id': message['call_id']} if message['call_id'] else {})}
    return message


def _from_ollama(message):
    calls = [(c.get('id'), c['function']['name'], c['function'].get('arguments') or {})
             for c in message.get('tool_calls') or []]
    if not all(isinstance(name, str) for _, name, _ in calls):
        raise TypeError('a tool has a name')
    return {
        'role': 'assistant',
        'content': message.get('content') or '',
        # Even if thinking is off, a model may do it.
        **({'thinking': message['thinking']} if message.get('thinking') else {}),
        'tool_calls': [{'id': id_, 'name': name, 'arguments': arguments}
                       for id_, name, arguments in calls],
    }
