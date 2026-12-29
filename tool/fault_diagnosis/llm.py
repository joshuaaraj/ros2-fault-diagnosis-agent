"""
What the diagnosis needs from an LLM, whichever provider runs it.

A conversation is a list of messages in a form of our own, which each adapter translates:

- `{'role': 'system' or 'user', 'content': text}`
- `{'role': 'assistant', 'content': text, 'tool_calls': [{'id', 'name', 'arguments'}]}`
- `{'role': 'tool', 'call_id', 'name', 'content': text}`, one for each tool call

A tool is a `{'name', 'description', 'parameters'}`, the last of them a JSON schema.
"""
from typing import NamedTuple, Protocol


class LLMError(Exception):
    """The LLM gave no usable reply. The message is shown to the user as it is."""


class LLMTimeout(LLMError):
    """The LLM did not reply in time."""


class Reply(NamedTuple):
    # An assistant message, as above.
    message: dict
    input_tokens: int
    output_tokens: int


class LLM(Protocol):
    # The provider, model, build, seed and settings, as report.json saves them.
    identity: dict

    def chat(self, messages, tools, timeout_s) -> Reply:
        """Return the next message, or raise LLMError. It never shortens the conversation."""
