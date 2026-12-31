"""Checks an LLM's diagnosis, but not whether its reasoning is right."""
import copy
import json

from fault_diagnosis.names import UnknownName
from fault_diagnosis.prompt import DEFINITIONS

# What a fault type is located by, besides its node. Anything else that the LLM gives is dropped.
WHERE = {
    'dead_node': (), 'qos_mismatch': ('topic',), 'slow_publisher': ('topic',),
    'stale_tf': ('frame',), 'wrong_remap': ('topic',),
}
# Without a topic, a wrong remap is of the node's own name, and a slow publisher has several.
REQUIRED = {'qos_mismatch', 'stale_tf'}


def _ids(meaning):
    return {'type': 'array', 'items': {'type': 'string'}, 'description': meaning}


SUBMIT = 'submit_diagnosis'

_TOOL = {
    'name': SUBMIT,
    'description': 'Submit the diagnosis. This ends the work.',
    'parameters': {
        'type': 'object',
        'properties': {
            'root_causes': {
                'type': 'array',
                'description': 'Every root cause; empty if there is none or none is known',
                'items': {
                    'type': 'object',
                    'properties': {
                        'fault_type': {'type': 'string', 'enum': list(DEFINITIONS)},
                        'node': {'type': 'string', 'description': 'The node at fault'},
                        'topic': {'type': 'string', 'description': (
                            'Required for a qos_mismatch, for a slow_publisher unless it sends '
                            'several topics too slowly, and for a wrong_remap of a topic')},
                        'frame': {'type': 'string', 'description': 'Required for a stale_tf'},
                        'explains': _ids('Every violation that it explains, its own too, such as '
                                         'M1'),
                        'evidence': _ids('What shows it, such as M1 or E1'),
                        'reason': {'type': 'string', 'description': 'One sentence'},
                    },
                    'required': ['fault_type', 'node', 'explains', 'evidence', 'reason'],
                },
            },
            'unexplained': _ids('Violations that no root cause explains, such as M1'),
            'unexplained_reason': {
                'type': 'string',
                'description': 'Why they are unexplained; required if there are any'},
        },
        'required': ['root_causes', 'unexplained'],
    },
}


def submit_tool(given):
    """Return the tool. Without a manifest, a dead node may have a name that nobody knows."""
    if given:
        return _TOOL
    tool = copy.deepcopy(_TOOL)
    cause = tool['parameters']['properties']['root_causes']['items']
    cause['required'].remove('node')
    cause['properties']['node']['description'] += (
        '. Leave it out only for a dead_node whose name is unknown, and give the topic')
    return tool


class InvalidSubmission(Exception):
    """A diagnosis that can't be accepted. The message is shown to the LLM."""


def check_submission(arguments, names, measurements, evidence, given, reviewing=False):
    """
    Return a submission in its final form, or raise InvalidSubmission with all that is wrong.

    `evidence` holds the IDs of the lookups that the LLM has seen. `given` says whether there is a
    manifest. If the LLM is `reviewing` the rules' answer, it must account for exactly the
    violations that the checks found. Otherwise, a violation is what the LLM says is one: to
    correct it would give the checks' result away.
    """
    return _Checker(names, measurements, evidence, given, reviewing).check(arguments)


class _Checker:
    def __init__(self, names, measurements, evidence, given, reviewing):
        self._names = names
        self._given = given
        self._measured = {m['id'] for m in measurements}
        self._not_run = {m['id'] for m in measurements if m['status'] == 'not_run'}
        self._passed = {
            m['id'] for m in measurements if reviewing and m['status'] == 'passed'}
        self._required = [
            m['id'] for m in measurements if reviewing and m['status'] == 'failed']
        self._citable = self._measured | set(evidence)
        # The node that sends each topic whose rate was measured.
        self._senders = {m['id']: m['node'] for m in measurements if m['check'] == 'min_rate'}
        self._problems = []

    def check(self, arguments):
        causes = _parsed(arguments.get('root_causes'))
        if not isinstance(causes, list):
            self._problems.append('root_causes must be a list')
            causes = []
        causes = [self._cause(c, f'root_causes[{i}]') for i, c in enumerate(causes)]
        unexplained = self._violations(arguments.get('unexplained'), 'unexplained')
        why = _text(arguments.get('unexplained_reason'))
        if unexplained and not why:
            self._problems.append('unexplained_reason is required if unexplained is not empty')
        for i in unexplained:
            if any(c and i in c['explains'] for c in causes):
                self._problems.append(f'{i} is both explained by a root cause and unexplained')
        accounted = {*unexplained, *(i for c in causes if c for i in c['explains'])}
        missing = [i for i in self._required if i not in accounted]
        if missing:
            self._problems.append(
                f'{", ".join(missing)} '
                + ('is a violation, so it' if len(missing) == 1 else 'are violations, so each')
                + ' must be under explains of a root cause, even if it is evidence too, or under '
                  'unexplained')
        located = [tuple(c[key] for key in ('fault_type', 'node', 'topic', 'frame'))
                   for c in causes
                   if c and (c['node'] or c['fault_type'] == 'dead_node' and c['topic'])]
        if len(set(located)) < len(located):
            self._problems.append('the same root cause is listed twice; combine the two')
        if self._problems:
            raise InvalidSubmission('; '.join(self._problems))
        return {'root_causes': causes, 'unexplained': unexplained,
                'unexplained_reason': why if unexplained else None}

    def _cause(self, cause, where):
        if not isinstance(cause, dict):
            self._problems.append(f'{where} must be an object')
            return None
        fault_type = cause.get('fault_type')
        if not isinstance(fault_type, str) or fault_type not in WHERE:
            self._problems.append(f'{where}: fault_type must be one of {", ".join(WHERE)}')
            fault_type = None
        checked = {'fault_type': fault_type, 'node': None, 'topic': None, 'frame': None}
        if not self._given and fault_type == 'dead_node' and not _text(cause.get('node')):
            if _text(cause.get('topic')):
                checked['topic'] = self._name('topic', cause.get('topic'), where)
            else:
                self._problems.append(f'{where}: no node is named, so give the topic that the '
                                      'unknown node should publish')
        else:
            checked['node'] = self._name('node', cause.get('node'), where)
        for kind in WHERE.get(fault_type, ()):
            if _text(cause.get(kind)) or fault_type in REQUIRED:
                checked[kind] = self._name(kind, cause.get(kind), where)
        checked['explains'] = self._violations(cause.get('explains'), f'{where}: explains')
        if (fault_type == 'slow_publisher' and checked['node'] and not checked['topic']
                and sum(self._senders.get(i) == checked['node'] for i in checked['explains']) == 1):
            self._problems.append(f'{where}: a topic is required, as {checked["node"]} sends only '
                                  'one of the topics whose rates this explains')
        if _parsed(cause.get('explains')) == []:
            self._problems.append(f'{where}: explains must name at least one violation')
        checked['evidence'] = self._cited(
            cause.get('evidence'), f'{where}: evidence', self._citable)
        if _parsed(cause.get('evidence')) == []:
            self._problems.append(f'{where}: evidence must name at least one ID')
        checked['reason'] = _text(cause.get('reason'))
        if not checked['reason']:
            self._problems.append(f'{where}: a reason is required')
        return checked

    def _name(self, kind, name, where):
        if not _text(name):
            self._problems.append(f'{where}: a {kind} is required')
            return None
        try:
            return self._names.find(kind, name)
        except UnknownName as error:
            self._problems.append(f'{where}: {error}')
            return None

    def _violations(self, ids, where):
        """Return the IDs of measurements that the LLM says are violations."""
        cited = self._cited(ids, where, self._measured)
        for i in cited:
            if i in self._not_run:
                self._problems.append(f'{where}: {i} could not be checked, so it is no violation')
            elif i in self._passed:
                self._problems.append(f'{where}: {i} passed its check, so it is no violation')
        return cited

    def _cited(self, ids, where, known):
        ids = _parsed(ids)
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            self._problems.append(f'{where} must be a list of IDs')
            return []
        unknown = [i for i in ids if i not in known]
        if unknown:
            kind = 'IDs of measurements (M)' if known == self._measured else 'IDs'
            self._problems.append(
                f'{where} must hold {kind} that you were given, not {", ".join(unknown)}')
        # Without repeats, in the order given.
        return [i for i in dict.fromkeys(ids) if i in known]


def _parsed(value):
    """Read a list that the LLM sent as JSON text, which only its form is wrong with."""
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            pass
    return value


def _text(value):
    return value.strip() if isinstance(value, str) else ''
