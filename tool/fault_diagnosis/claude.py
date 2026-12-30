"""Reaches Claude, a hosted model that costs money, through Anthropic's native API."""
import json
import os

from fault_diagnosis.files import InputError
from fault_diagnosis.llm import (
    CONTEXT_LIMIT, CONTEXT_TOKENS, OUTPUT_LIMIT, REFUSAL, LLMError, LLMServerError,
    LLMSpendingCap, Reply, timed_out, within)

NAME_PREFIX = 'claude-'
KEY_VARIABLE = 'ANTHROPIC_API_KEY'
# Fixed here, so that an update of the SDK can't change it.
API_VERSION = '2026-10-21'
EFFORTS = ('high', 'medium')

# Its thinking can't be turned off and counts as output, so it gets more than a local model.
MAX_OUTPUT_TOKENS = 16000
# For the connection only, which is there at once or not at all.
CONNECT_TIMEOUT_S = 10

# Dollars per million tokens, from platform.claude.com/docs/en/about-claude/pricing on 2026-12-29.
# A cache write is one that lasts 5 minutes.
PRICES = {
    'claude-opus-5-6': {'input': 4, 'cache_write': 5, 'cache_read': 0.20, 'output': 20},
    'claude-sonnet-5-6': {'input': 2, 'cache_write': 2.50, 'cache_read': 0.10, 'output': 10},
}
CACHED = {'type': 'ephemeral'}
THINKING = {'type': 'adaptive', 'display': 'summarized'}

# More than what the API adds to a request by itself, such as how to use tools.
ADDED_TOKENS = 1000

CUT_OFF = {
    'max_tokens': OUTPUT_LIMIT,
    'model_context_window_exceeded': CONTEXT_LIMIT,
    'refusal': REFUSAL,
}


class Claude:
    """An LLM, as llm.py describes it, for one diagnosis."""

    max_output_tokens = MAX_OUTPUT_TOKENS

    def __init__(self, model, effort=EFFORTS[0], max_dollars=None):
        """
        Raise InputError if the model can't be used.

        A missing key is no error yet: `key_problem` says so, and `chat` raises it.
        """
        if model not in PRICES:
            raise InputError(f'there is no {model} here; choose from {", ".join(PRICES)}')
        try:
            # Only needed here, so that the rules and local models work without it.
            import anthropic
        except ModuleNotFoundError as error:
            raise InputError(
                f'{model} needs the package {error.name}: pip install "./tool[claude]"') from error
        self._sdk = anthropic
        self._model = model
        self._effort = effort
        self._prices = PRICES[model]
        self._max_dollars = max_dollars
        self.dollars = 0.0
        self.dollars_at_risk = 0.0
        # How many messages the last reply ended, and the tokens they have, with all thinking.
        self._counted = (0, 0)
        self._thinking_tokens = 0
        self._key = os.environ.get(KEY_VARIABLE, '').strip()
        self.key_problem = None
        if not self._key:
            self.key_problem = (
                f'{model} needs an API key in the environment variable {KEY_VARIABLE}')
        elif not (self._key.isascii() and self._key.isprintable()):
            self.key_problem = (
                f'the environment variable {KEY_VARIABLE} does not hold an API key')
        self._client = None if self.key_problem else anthropic.Anthropic(
            api_key=self._key, max_retries=0,
            default_headers={'anthropic-version': API_VERSION})
        self.identity = {
            'provider': 'anthropic',
            'provider_version': API_VERSION,
            'model': model,
            'build': None,
            # The API takes neither a seed nor a temperature.
            'seed': None,
            'settings': {'temperature': None, 'effort': effort, 'thinking': THINKING['type'],
                         'context_tokens': CONTEXT_TOKENS},
        }

    def chat(self, messages, tools, timeout_s):
        if self.key_problem:
            raise LLMError(self.key_problem)
        cost = self._highest_cost(messages, tools)
        self._check_cap(cost)
        self.dollars_at_risk += cost
        message = self._send(messages, tools, timeout_s, cost)
        try:
            usage = message.usage
            read = usage.cache_read_input_tokens or 0
            write = usage.cache_creation_input_tokens or 0
            input_tokens = usage.input_tokens + read + write
            output_tokens = usage.output_tokens
            dollars = (usage.input_tokens * self._prices['input']
                       + read * self._prices['cache_read'] + write * self._prices['cache_write']
                       + output_tokens * self._prices['output']) / 1e6
            thinking = usage.output_tokens_details
            thinking_tokens = thinking.thinking_tokens if thinking else 0
            reply = _from_anthropic(message.content)
            cut_off = CUT_OFF.get(message.stop_reason)
        except (AttributeError, TypeError) as error:
            raise LLMServerError('Anthropic sent a reply that is not a message') from error
        self.dollars_at_risk -= cost
        self.dollars += dollars
        self._counted = (len(messages) + 1, input_tokens + output_tokens)
        self._thinking_tokens += thinking_tokens
        # The model has room for far more, but gets as much as a local one, which doesn't think.
        if input_tokens + output_tokens - self._thinking_tokens > CONTEXT_TOKENS:
            cut_off = cut_off or CONTEXT_LIMIT
        return Reply(reply, input_tokens, output_tokens, cut_off, read, write)

    def _highest_cost(self, messages, tools):
        """Return the most that the next request can cost, in dollars."""
        count, tokens = self._counted
        new = messages[count:] if count else [messages, tools]
        # A token is at least one byte.
        tokens += len(json.dumps(new, ensure_ascii=False).encode(errors='replace')) + ADDED_TOKENS
        return (tokens * self._prices['cache_write']
                + MAX_OUTPUT_TOKENS * self._prices['output']) / 1e6

    def _check_cap(self, cost):
        spent = self.dollars + self.dollars_at_risk
        if self._max_dollars is not None and spent + cost > self._max_dollars:
            raise LLMSpendingCap(
                f'the next request to the LLM could pass the spending cap of '
                f'${self._max_dollars:.2f}: up to ${spent:.4f} was spent, and it could cost up to '
                f'${cost:.4f}')

    def _send(self, messages, tools, timeout_s, cost):
        """Return the API's answer, or raise LLMError. Free failures no longer count as a risk."""
        sdk = self._sdk
        system, *rest = messages
        try:
            return within(timeout_s, 'Anthropic', lambda: self._client.messages.create(
                model=self._model,
                max_tokens=MAX_OUTPUT_TOKENS,
                # One mark for what every diagnosis starts with, and one for this conversation.
                system=[{'type': 'text', 'text': _valid(system['content']),
                         'cache_control': CACHED}],
                cache_control=CACHED,
                messages=_to_anthropic(rest),
                tools=[{'name': tool['name'], 'description': tool['description'],
                        'input_schema': tool['parameters']} for tool in tools],
                thinking=THINKING,
                output_config={'effort': self._effort},
                timeout=sdk.Timeout(timeout_s, connect=min(CONNECT_TIMEOUT_S, timeout_s))))
        except sdk.APIStatusError as error:
            self.dollars_at_risk -= cost
            text = f'Anthropic answered with an error: {self._hide_key(_error_text(error))}'
            if error.status_code == 429 or error.status_code >= 500:
                raise LLMServerError(text, _retry_after_s(error)) from None
            raise LLMError(text) from None
        except sdk.APIConnectionError as error:
            # Its name is the only thing that the SDK leaves of the HTTP library.
            cause = type(error.__cause__).__name__
            if cause in ('ConnectError', 'ConnectTimeout', 'UnsupportedProtocol'):
                self.dollars_at_risk -= cost
                raise LLMError(
                    f'cannot reach Anthropic: {self._hide_key(str(error))}') from None
            if isinstance(error, sdk.APITimeoutError):
                raise timed_out('Anthropic', timeout_s) from None
            raise LLMServerError(
                f'the connection to Anthropic broke: {self._hide_key(str(error))}') from None
        except (sdk.APIError, ValueError) as error:
            raise LLMServerError('Anthropic sent a reply that is not a message') from error

    def _hide_key(self, text):
        return text.replace(self._key, '<key>')


def _error_text(error):
    try:
        return str(error.body['error']['message'])
    except (KeyError, TypeError):
        return f'HTTP status {error.status_code}'


def _retry_after_s(error):
    try:
        return max(float(error.response.headers['retry-after']), 0)
    except (KeyError, ValueError):
        return 0


def _to_anthropic(messages):
    translated = []
    for message in messages:
        if message['role'] == 'assistant':
            # Exactly as they came, or the API rejects the thinking among them. It accepts no
            # empty message, but two of the user's in a row.
            if message['blocks']:
                translated.append({'role': 'assistant', 'content': message['blocks']})
            continue
        block = {'type': 'text', 'text': _valid(message['content'])}
        if message['role'] == 'tool':
            block = {'type': 'tool_result', 'tool_use_id': message['call_id'],
                     'content': _valid(message['content'])}
        # All results of one turn have to be in one message.
        if translated and translated[-1]['role'] == 'user':
            translated[-1]['content'].append(block)
        else:
            translated.append({'role': 'user', 'content': [block]})
    return translated


def _valid(text):
    """Replace what is no valid Unicode, such as in a name of a broken node. The SDK rejects it."""
    return text.encode(errors='replace').decode()


def _from_anthropic(content):
    def texts(kind):
        return '\n'.join(getattr(b, kind) for b in content if b.type == kind)

    thinking = texts('thinking')
    return {
        'role': 'assistant',
        'content': texts('text'),
        **({'thinking': thinking} if thinking else {}),
        'tool_calls': [{'id': b.id, 'name': b.name, 'arguments': b.input}
                       for b in content if b.type == 'tool_use'],
        'blocks': [b.to_dict() for b in content],
    }
