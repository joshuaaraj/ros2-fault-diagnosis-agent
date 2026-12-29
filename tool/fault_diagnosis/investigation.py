"""The loop in which an LLM looks things up in a recording until it submits a diagnosis."""
import time

from fault_diagnosis.llm import LLMError, LLMTimeout
from fault_diagnosis.lookups import TOOLS, LookupFailed, Lookups, dump
from fault_diagnosis.names import Names
from fault_diagnosis.prompt import starting_message, system_message
from fault_diagnosis.submission import SUBMIT, InvalidSubmission, check_submission, submit_tool

# A turn is one reply of the LLM, with any number of tool calls.
MAX_TURNS = 12
MAX_S = 300

NO_CALL = 'Call a tool. To finish, call submit_diagnosis.'


def investigate(llm, recording, manifest, measurements, observations):
    """
    Let the LLM diagnose a recording.

    Return its `submission`, or None if it made none, the `evidence` it looked up, the `llm`
    section of report.json, and the `transcript`, which starts with the tools it was given.
    """
    return _Investigation(llm, recording, manifest, measurements, observations).run()


class _Investigation:
    def __init__(self, llm, recording, manifest, measurements, observations):
        self._llm = llm
        self._measurements = measurements
        self._names = Names(recording, manifest)
        self._lookups = Lookups(recording, manifest, self._names)
        self._given = manifest['given']
        self._tools = [*TOOLS, submit_tool(self._given)]
        self._messages = [
            {'role': 'system', 'content': system_message(self._given)},
            {'role': 'user',
             'content': starting_message(manifest, measurements, observations)}]
        self._evidence = []
        self._other_calls = []
        self._submission = None
        self._turns = self._input_tokens = self._output_tokens = 0

    def run(self):
        start = time.monotonic()
        stopped, error = self._converse(start + MAX_S)
        return {
            'submission': self._submission,
            'evidence': self._evidence,
            'llm': {
                **self._llm.identity,
                'turns': self._turns,
                'tool_calls': len(self._evidence) + len(self._other_calls),
                'input_tokens': self._input_tokens,
                'output_tokens': self._output_tokens,
                # The LLM reads the whole conversation again in each turn, and each time counts.
                'tokens': self._input_tokens + self._output_tokens,
                'time_s': round(time.monotonic() - start, 3),
                'stopped_because': stopped,
                'error': error,
                # The calls that gave no evidence: those that failed, and submissions.
                'other_calls': self._other_calls,
            },
            'transcript': [{'tools': self._tools}, *self._messages],
        }

    def _converse(self, end):
        """Return why the conversation stopped, and the error if there was one."""
        while self._turns < MAX_TURNS:
            left_s = end - time.monotonic()
            if left_s <= 0:
                return 'time limit', None
            try:
                reply = self._llm.chat(self._messages, self._tools, left_s)
            except LLMTimeout:
                return 'time limit', None
            except LLMError as error:
                return 'LLM error', str(error)
            self._turns += 1
            self._input_tokens += reply.input_tokens
            self._output_tokens += reply.output_tokens
            self._messages.append(reply.message)
            # It can't cite what it hasn't seen yet.
            seen = [e['id'] for e in self._evidence]
            for call in reply.message['tool_calls']:
                self._messages.append({
                    'role': 'tool', 'call_id': call['id'], 'name': call['name'],
                    'content': dump(self._answer(call['name'], call['arguments'], seen))})
                if self._submission:
                    return 'submitted', None
            if not reply.message['tool_calls']:
                self._messages.append({'role': 'user', 'content': NO_CALL})
        return 'turn limit', None

    def _answer(self, name, arguments, seen):
        """Carry out a tool call and return its result."""
        try:
            if not isinstance(arguments, dict):
                raise LookupFailed('the arguments must be an object')
            if name == SUBMIT:
                self._submission = check_submission(
                    arguments, self._names, self._measurements, seen, self._given)
                result = {'accepted': True}
            elif name in {tool['name'] for tool in TOOLS}:
                result, summary = self._lookups.call(name, arguments)
                evidence_id = f'E{len(self._evidence) + 1}'
                self._evidence.append({
                    'id': evidence_id, 'tool': name, 'arguments': arguments,
                    'result': result, 'summary': summary})
                return {'id': evidence_id, **result}
            else:
                raise LookupFailed(f'there is no tool {name!r}; the tools are '
                                   + ', '.join(tool['name'] for tool in self._tools))
        except (LookupFailed, InvalidSubmission) as error:
            result = {'error': str(error)}
        self._other_calls.append({'tool': name, 'arguments': arguments, 'result': result})
        return result
