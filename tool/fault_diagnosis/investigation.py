"""The loop in which an LLM looks things up in a recording until it submits a diagnosis."""
import time

from fault_diagnosis.llm import (
    CONTEXT_LIMIT, LLMContextFull, LLMError, LLMServerError, LLMSpendingCap, LLMTimeout)
from fault_diagnosis.lookups import TOOLS, LookupFailed, Lookups, dump
from fault_diagnosis.names import Names
from fault_diagnosis.prompt import starting_message, system_message
from fault_diagnosis.submission import SUBMIT, InvalidSubmission, check_submission, submit_tool

# A turn is one reply of the LLM, with any number of tool calls.
MAX_TURNS = 12
MAX_CALLS = 30
MAX_S = 300
# How long to wait before each retry of a request that the server failed to answer.
RETRY_WAITS_S = (1, 4)

# Why a conversation stopped, besides the limits that llm.py names. All but the first are failures.
SUBMITTED = 'submitted'
TURN_LIMIT = 'turn limit'
CALL_LIMIT = 'tool call limit'
TIME_LIMIT = 'time limit'
NO_TOOL_CALL = 'no tool call'
INVALID_ANSWER = 'invalid answer'
SERVER_ERROR = 'server error'
SPENDING_CAP = 'spending cap'

NO_CALL = 'Call a tool. To finish, call submit_diagnosis.'
LAST_TURN = ('This is your last turn. Only submit_diagnosis is accepted now; anything else ends '
             'the work without a diagnosis.')
REFUSED = 'not carried out: only submit_diagnosis is accepted now'


def investigate(llm, recording, manifest, measurements, observations, rules_answer=None):
    """
    Let the LLM diagnose a recording, or review the rules' answer if there is one.

    Return its `submission`, or None if it made none, the `evidence` it looked up, the `llm`
    section of report.json, and the `transcript`, which starts with the tools it was given.
    """
    return _Investigation(
        llm, recording, manifest, measurements, observations, rules_answer).run()


class _Investigation:
    def __init__(self, llm, recording, manifest, measurements, observations, rules_answer):
        self._llm = llm
        self._measurements = measurements
        self._names = Names(recording, manifest)
        self._lookups = Lookups(recording, manifest, self._names)
        self._given = manifest['given']
        self._reviewing = rules_answer is not None
        self._tools = [*TOOLS, submit_tool(self._given)]
        self._messages = [
            {'role': 'system', 'content': system_message(self._given)},
            {'role': 'user',
             'content': starting_message(manifest, measurements, observations, rules_answer)}]
        self._evidence = []
        self._other_calls = []
        self._submission = None
        self._server_errors = []
        self._turns = self._input_tokens = self._output_tokens = 0
        self._cached_tokens = self._cache_write_tokens = 0

    def run(self):
        start = time.monotonic()
        error = None
        try:
            stopped, error = self._converse(start + MAX_S)
        except LLMTimeout:
            stopped = TIME_LIMIT
        except LLMContextFull as full:
            stopped, error = CONTEXT_LIMIT, str(full)
        except LLMSpendingCap as cap:
            stopped, error = SPENDING_CAP, str(cap)
        except LLMError as failure:
            stopped, error = SERVER_ERROR, str(failure)
        return {
            'submission': self._submission,
            'evidence': self._evidence,
            'llm': {
                **self._llm.identity,
                'max_output_tokens': self._llm.max_output_tokens,
                'turns': self._turns,
                'tool_calls': self._calls(),
                'input_tokens': self._input_tokens,
                'output_tokens': self._output_tokens,
                # These two are part of the input tokens.
                'cached_tokens': self._cached_tokens,
                'cache_write_tokens': self._cache_write_tokens,
                # The LLM reads the whole conversation again in each turn, and each time counts.
                'tokens': self._input_tokens + self._output_tokens,
                # Both are null for a local model.
                'dollars': _rounded(self._llm.dollars),
                'dollars_at_risk': _rounded(self._llm.dollars_at_risk),
                'time_s': round(time.monotonic() - start, 3),
                'stopped_because': stopped,
                # Whether the LLM, its server or the user's cap is why there is no answer.
                'failed_by': {SUBMITTED: None, SERVER_ERROR: 'server',
                              SPENDING_CAP: 'cap'}.get(stopped, 'model'),
                'error': error,
                # The errors after which the same request was sent again.
                'server_errors': self._server_errors,
                # The calls that gave no evidence: those that failed, and submissions. Those refused
                # after a limit are only in the transcript.
                'other_calls': self._other_calls,
            },
            'transcript': [{'tools': self._tools}, *self._messages],
        }

    def _calls(self):
        """Return how many calls were made, without those that were refused."""
        return len(self._evidence) + len(self._other_calls)

    def _converse(self, end):
        """Return why the conversation stopped, and the error if there was one."""
        # The limit that was reached, once only a submission is accepted.
        limit = None
        # Each of these is done only once.
        reminded = sent_back = False
        while True:
            reply = self._ask(end)
            self._turns += 1
            self._input_tokens += reply.input_tokens
            self._output_tokens += reply.output_tokens
            self._cached_tokens += reply.cached_tokens
            self._cache_write_tokens += reply.cache_write_tokens
            self._messages.append(reply.message)
            if reply.cut_off:
                return reply.cut_off, None
            calls = reply.message['tool_calls']
            # It can't cite what it hasn't seen yet.
            seen = [e['id'] for e in self._evidence]
            invalid = None
            for call in calls:
                submits = call['name'] == SUBMIT
                refused = not submits and (limit or self._calls() >= MAX_CALLS)
                result = ({'error': REFUSED} if refused
                          else self._answer(call['name'], call['arguments'], seen))
                self._messages.append({
                    'role': 'tool', 'call_id': call['id'], 'name': call['name'],
                    'content': dump(result)})
                if self._submission:
                    return SUBMITTED, None
                if submits:
                    invalid = result['error']
                elif limit:
                    return limit, None
            advice = []
            if invalid:
                # Several in one turn are one, as the LLM had not seen the first error.
                if sent_back:
                    return INVALID_ANSWER, invalid
                sent_back = True
            elif not calls:
                if limit:
                    return limit, None
                if reminded:
                    return NO_TOOL_CALL, None
                reminded = True
                advice.append(NO_CALL)
            if not limit and self._calls() >= MAX_CALLS:
                limit = CALL_LIMIT
            elif not limit and self._turns >= MAX_TURNS - 1:
                limit = TURN_LIMIT
            if limit:
                advice.append(LAST_TURN)
            if advice:
                self._messages.append({'role': 'user', 'content': ' '.join(advice)})

    def _ask(self, end):
        """Return the next reply. Ask again if the server fails, but not beyond the end."""
        for wait_s in (*RETRY_WAITS_S, None):
            left_s = end - time.monotonic()
            if left_s <= 0:
                raise LLMTimeout('the time is over')
            try:
                return self._llm.chat(self._messages, self._tools, left_s)
            except LLMServerError as error:
                if wait_s is None:
                    raise
                wait_s = max(wait_s, error.retry_after_s)
                if time.monotonic() + wait_s >= end:
                    raise
                self._server_errors.append(str(error))
                time.sleep(wait_s)

    def _answer(self, name, arguments, seen):
        """Carry out a tool call and return its result."""
        try:
            if not isinstance(arguments, dict):
                raise LookupFailed('the arguments must be an object')
            if name == SUBMIT:
                self._submission = check_submission(
                    arguments, self._names, self._measurements, seen, self._given,
                    self._reviewing)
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


def _rounded(dollars):
    return None if dollars is None else round(dollars, 6)
