"""
What the diagnosis needs from an LLM, whichever provider runs it.

A conversation is a list of messages in a form of our own, which each adapter translates:

- `{'role': 'system' or 'user', 'content': text}`
- `{'role': 'assistant', 'content': text, 'tool_calls': [{'id', 'name', 'arguments'}]}`
  An adapter may add `thinking`, a text, and what it needs to send the message again.
- `{'role': 'tool', 'call_id', 'name', 'content': text}`, one for each tool call

A tool is a `{'name', 'description', 'parameters'}`, the last of them a JSON schema.
"""
import queue
import threading
from typing import NamedTuple, Optional, Protocol

# Every adapter applies this limit.
CONTEXT_TOKENS = 32768

# Why a reply was cut off, or the conversation can't go on.
OUTPUT_LIMIT = 'output limit'
CONTEXT_LIMIT = 'context limit'
REFUSAL = 'refusal'


class LLMError(Exception):
    """There is no usable reply. The message is shown to the user as it is."""


class LLMTimeout(LLMError):
    """The LLM did not reply in time."""


class LLMContextFull(LLMError):
    """The conversation is longer than the context."""


class LLMServerError(LLMError):
    """The server failed or is too busy. The same request may work if it is sent again."""

    def __init__(self, message, retry_after_s=0):
        super().__init__(message)
        # How long the server asked to wait.
        self.retry_after_s = retry_after_s


class LLMSpendingCap(LLMError):
    """The next request could cost more than the user allows, so it was not sent."""


class Reply(NamedTuple):
    # An assistant message, as above.
    message: dict
    input_tokens: int
    output_tokens: int
    # OUTPUT_LIMIT, CONTEXT_LIMIT or REFUSAL if the reply is not complete.
    cut_off: Optional[str] = None
    # How many of the input tokens were read from a cache, and written to it.
    cached_tokens: int = 0
    cache_write_tokens: int = 0


class LLM(Protocol):
    # The provider, model, build, seed and settings, as report.json saves them. What only the
    # server knows is None until it was reached.
    identity: dict
    # The most tokens in one reply.
    max_output_tokens: int
    # What the replies so far cost, or None if the model has no price.
    dollars: Optional[float]
    # What requests that got no reply may have cost besides, at most. None if there is no price.
    dollars_at_risk: Optional[float]

    def chat(self, messages, tools, timeout_s) -> Reply:
        """
        Return the next message, or raise LLMError.

        It never shortens the conversation, and leaves it to the caller to try again.
        """


def timed_out(server, timeout_s):
    return LLMTimeout(f'{server} did not answer within {timeout_s:.0f} s')


def within(timeout_s, server, work):
    """Return what `work` returns, or raise what it raises, or LLMTimeout after `timeout_s`."""
    # The timeout of a socket starts again with every byte, so a slow answer could take for ever.
    # A thread can be left behind instead.
    done = queue.SimpleQueue()

    def run():
        try:
            done.put((work(), None))
        except Exception as error:  # Raised again below.
            done.put((None, error))

    threading.Thread(target=run, daemon=True).start()
    try:
        answer, error = done.get(timeout=timeout_s)
    except queue.Empty:
        raise timed_out(server, timeout_s) from None
    if error:
        raise error
    return answer
