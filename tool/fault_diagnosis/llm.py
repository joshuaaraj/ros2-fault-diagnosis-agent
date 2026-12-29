"""
What the diagnosis needs from an LLM, whichever provider runs it.

A conversation is a list of messages in a form of our own, which each adapter translates:

- `{'role': 'system' or 'user', 'content': text}`
- `{'role': 'assistant', 'content': text, 'tool_calls': [{'id', 'name', 'arguments'}]}`
- `{'role': 'tool', 'call_id', 'name', 'content': text}`, one for each tool call

A tool is a `{'name', 'description', 'parameters'}`, the last of them a JSON schema.
"""
from typing import NamedTuple, Optional, Protocol

# Every adapter applies these limits.
MAX_OUTPUT_TOKENS = 4096
CONTEXT_TOKENS = 32768

# Why a reply was cut off, or the conversation can't go on.
OUTPUT_LIMIT = 'output limit'
CONTEXT_LIMIT = 'context limit'


class LLMError(Exception):
    """The server gave no usable reply. The message is shown to the user as it is."""


class LLMTimeout(LLMError):
    """The LLM did not reply in time."""


class LLMContextFull(LLMError):
    """The conversation is longer than the context."""


class LLMServerError(LLMError):
    """The server failed or is too busy. The same request may work if it is sent again."""


class Reply(NamedTuple):
    # An assistant message, as above.
    message: dict
    input_tokens: int
    output_tokens: int
    # OUTPUT_LIMIT or CONTEXT_LIMIT if the reply is not complete.
    cut_off: Optional[str] = None


class LLM(Protocol):
    # The provider, model, build, seed and settings, as report.json saves them. What only the
    # server knows is None until it was reached.
    identity: dict

    def chat(self, messages, tools, timeout_s) -> Reply:
        """
        Return the next message, or raise LLMError.

        It never shortens the conversation, and leaves it to the caller to try again.
        """
