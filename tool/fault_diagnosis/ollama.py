"""Reaches a local model through Ollama's native API."""
import http.client
import json
import urllib.error
import urllib.request

from fault_diagnosis.files import InputError
from fault_diagnosis.llm import LLMError, LLMTimeout, Reply

DEFAULT_MODEL = 'qwen3.5:9b'
DEFAULT_URL = 'http://localhost:11434'

# A name such as qwen3.5:9b can later stand for other weights, so results made with it are only
# comparable if the build is the same.
PINNED_BUILDS = {
    'qwen3.5:9b': '56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90',
}

# What differs from the settings that a model ships with. A model may ship with a presence penalty,
# which would punish it for repeating the names and IDs that it has to cite.
OPTIONS = {'num_ctx': 32768, 'presence_penalty': 0}
THINK = False

SETUP_TIMEOUT_S = 10


class Ollama:
    """An LLM, as llm.py describes it."""

    def __init__(self, model, seed, url=DEFAULT_URL):
        """Raise InputError if the model can't be used."""
        self._url = url.rstrip('/')
        self._seed = seed
        self._model = model if ':' in model else f'{model}:latest'
        try:
            version = self._send('/api/version')['version']
            builds = {m['name']: m['digest'] for m in self._send('/api/tags')['models']}
            if self._model not in builds:
                raise InputError(f'Ollama has no model {self._model}; get it with '
                                 f'"ollama pull {self._model}"')
            shown = self._send('/api/show', {'model': self._model})
        except LLMError as error:
            raise InputError(str(error)) from error
        except (KeyError, TypeError) as error:
            raise InputError(f'{self._url} does not answer like Ollama') from error
        self._check_build(builds[self._model])
        if 'tools' not in shown.get('capabilities', ()):
            raise InputError(f'{self._model} cannot call tools, so it cannot diagnose')
        self.identity = {
            'provider': 'ollama',
            'provider_version': version,
            'model': self._model,
            'build': builds[self._model],
            'seed': seed,
            'settings': {**_shipped(shown.get('parameters') or ''), **OPTIONS, 'think': THINK},
        }

    def _check_build(self, build):
        pinned = PINNED_BUILDS.get(self._model, build)
        if build != pinned:
            raise InputError(
                f'{self._model} is build {build[:12]}, but this tool is made for {pinned[:12]}. '
                f'Update it with "ollama pull {self._model}". To use this build anyway, copy it to '
                'another name with "ollama cp" and choose that with --model')

    def chat(self, messages, tools, timeout_s):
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
        }, timeout_s)
        try:
            if response.get('done_reason') == 'length':
                raise LLMError('the reply was cut off, as the context is full')
            message = _from_ollama(response['message'])
            return Reply(message, response.get('prompt_eval_count', 0),
                         response.get('eval_count', 0))
        except (KeyError, TypeError, AttributeError) as error:
            raise LLMError('Ollama sent a reply that is not a chat message') from error

    def _send(self, path, body=None, timeout_s=SETUP_TIMEOUT_S):
        data = None if body is None else json.dumps(body).encode()
        try:
            request = urllib.request.Request(
                self._url + path, data, {'Content-Type': 'application/json'})
            with urllib.request.urlopen(request, timeout=timeout_s) as response:
                return json.load(response)
        except urllib.error.HTTPError as error:
            raise LLMError(f'Ollama answered with an error: {_error_text(error)}') from error
        except (OSError, http.client.HTTPException, ValueError) as error:
            if isinstance(getattr(error, 'reason', error), TimeoutError):
                raise LLMTimeout(f'Ollama did not answer within {timeout_s:.0f} s') from error
            raise LLMError(f'cannot use Ollama at {self._url}: {error}') from error


def _error_text(error):
    try:
        return json.load(error)['error']
    except (OSError, ValueError, KeyError, TypeError):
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
