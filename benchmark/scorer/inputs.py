"""Reads saved reports and the harness's trial log. Anything inconsistent stops the scoring."""
import json
from typing import NamedTuple

from scorer.marking import FAULT_TYPES, WITH_CAUSES, WITHOUT_CAUSES, Mark, mark

VARIANTS = ('rules-only', 'hybrid', 'LLM-only')
MAJORITY = {5: 3, 3: 2}
RUNS = ('local', 'reference', 'no-manifest')


class InputError(Exception):
    """An input that can't be scored. The message is shown to the user as it is."""


class Trials(NamedTuple):
    planned: int  # per scenario
    recordings: dict  # recording hash -> (scenario, trial)
    excluded: dict  # scenario -> reason
    discarded: list
    reruns: list


class Diagnosis(NamedTuple):
    mark: Mark
    outcome: str
    fallback: bool
    llm: dict  # None if no LLM was called


def read_trials(path, scenarios):
    log = _read_json(path)
    with _Fields(path):
        planned = log['trials_per_scenario']
        if planned not in MAJORITY:
            raise InputError(f'{path}: trials_per_scenario must be 5 or 3, not {planned}')
        recordings, seen = {}, set()
        for entry in log['recordings']:
            sha256, key = entry['sha256'], (entry['scenario'], entry['trial'])
            if entry['scenario'] not in scenarios:
                raise InputError(f'{path}: unknown scenario {entry["scenario"]}')
            if entry['trial'] not in range(1, planned + 1):
                raise InputError(f'{path}: {key[0]} has a trial {key[1]}, '
                                 f'but {planned} are planned')
            if sha256 in recordings or key in seen:
                raise InputError(f'{path}: {key[0]} trial {key[1]} or its recording '
                                 'is listed twice')
            recordings[sha256] = key
            seen.add(key)
        excluded = {}
        for entry in log['excluded_scenarios']:
            if entry['scenario'] not in scenarios:
                raise InputError(f'{path}: unknown scenario {entry["scenario"]}')
            if entry['scenario'] in excluded:
                raise InputError(f'{path}: {entry["scenario"]} is excluded twice')
            excluded[entry['scenario']] = entry['reason']
        discarded = [(d['scenario'], d['reason']) for d in log['discarded_trials']]
        reruns = [(r['run'], r['variant']) for r in log['setup_reruns']]
        for scenario, _ in discarded:
            if scenario not in scenarios:
                raise InputError(f'{path}: unknown scenario {scenario}')
        for run, variant in reruns:
            if run not in RUNS or variant not in VARIANTS:
                raise InputError(f'{path}: unknown rerun of {variant} in {run}')
    return Trials(planned, recordings, excluded, discarded, reruns)


def read_run(name, folder, trials, scenarios):
    """Return {(scenario, trial, variant): Diagnosis} for every report.json under a folder.

    Reports of an excluded scenario are left out.
    """
    if not folder.is_dir():
        raise InputError(f'{folder} is not a folder')
    diagnoses = {}
    for path in sorted(folder.rglob('report.json')):
        report = _read_json(path)
        with _Fields(path):
            variant, answer = report['variant'], report['answer']
            if variant not in VARIANTS:
                raise InputError(f'{path}: unknown variant {variant}')
            if report['recording']['sha256'] not in trials.recordings:
                raise InputError(f'{path}: its recording is not in the trial log')
            scenario, trial = trials.recordings[report['recording']['sha256']]
            if scenario in trials.excluded:
                continue
            _check_run(path, name, report, scenarios[scenario]['group'], trial)
            _check_answer(path, answer, nameless=name == 'no-manifest')
            if (scenario, trial, variant) in diagnoses:
                raise InputError(f'{path}: a second {variant} report for {scenario} trial {trial}')
            diagnoses[scenario, trial, variant] = Diagnosis(
                mark(answer, scenarios[scenario]['root_causes'],
                     either_endpoint=name == 'no-manifest'),
                answer['outcome'], answer['fallback_reason'] is not None,
                _usage(report['llm'], name))
    return diagnoses


def _check_run(path, name, report, group, trial):
    if (report['manifest'] is None) != (name == 'no-manifest'):
        raise InputError(f'{path}: made with{"out" if report["manifest"] is None else ""} a '
                         f'manifest, so it does not belong in the {name} run')
    if name != 'local' and trial != 1:
        raise InputError(f'{path}: the {name} run uses only trial 1, not trial {trial}')
    if name == 'no-manifest' and group == 'hard':
        raise InputError(f'{path}: the no-manifest run has no hard scenarios')
    if name == 'reference' and report['variant'] == 'rules-only':
        raise InputError(f'{path}: the reference run has only the LLM variants')


def _check_answer(path, answer, nameless):
    """`nameless` accepts a dead node without a name, which only a manifest could tell."""
    causes, outcome = answer['root_causes'], answer['outcome']
    if outcome not in (WITH_CAUSES if causes else WITHOUT_CAUSES):
        raise InputError(f'{path}: outcome {outcome!r} with {len(causes)} root causes')
    for cause in causes:
        if cause['fault_type'] not in FAULT_TYPES:
            raise InputError(f'{path}: unknown fault type {cause["fault_type"]}')
        if not (_is_location(cause) or nameless and cause['fault_type'] == 'dead_node'
                and cause['location'] is None):
            raise InputError(f'{path}: a root cause must have one node as its location, '
                             'or both nodes of a QoS mismatch')
        cause['topic']  # must be there, even if null


def _is_location(cause):
    location = cause['location']
    if isinstance(location, list) and cause['fault_type'] == 'qos_mismatch':
        return len(location) == 2 and all(isinstance(node, str) for node in location)
    return isinstance(location, str)


def _usage(llm, run):
    if llm is None:
        return None
    fields = ('time_s', 'tokens', 'tool_calls') + (('dollars',) if run == 'reference' else ())
    return {field: llm[field] for field in fields}


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except OSError as error:
        raise InputError(f'cannot read {path}: {error.strerror}') from error
    except ValueError as error:
        raise InputError(f'{path} is not valid JSON: {error}') from error


class _Fields:
    """Turns a missing or misshapen field into an error that names the file."""

    def __init__(self, path):
        self.path = path

    def __enter__(self):
        return self

    def __exit__(self, kind, error, traceback):
        if kind is KeyError:
            raise InputError(f'{self.path}: no {error} field') from error
        if kind is TypeError:
            raise InputError(f'{self.path}: a field has the wrong form ({error})') from error
