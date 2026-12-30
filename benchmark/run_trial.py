#!/usr/bin/env python3
"""Run one trial of a scenario: launch, inject, record, check, diagnose and score it."""
import argparse
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

from harness.checks import check_trial
from harness.injection import Injection
from harness.lab import NODES, Lab, LabError, TrialFailure
from harness.log import TrialLog
from scorer.inputs import InputError, read_run, read_trials
from scorer.scenarios import load_scenarios

ATTEMPTS = 3
VARIANT = 'rules-only'


def main(argv=None, lab=None):
    """
    Return 0 if a trial was scored, right or wrong, or only recorded as asked, 1 if the scenario
    is broken, 2 on errors.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenario', help='such as B5')
    parser.add_argument('--out', type=Path, default=Path('runs/benchmark'), metavar='FOLDER',
                        help='where everything is saved; a second trial of a scenario is added '
                             'to the first (default: runs/benchmark)')
    parser.add_argument('--no-diagnosis', action='store_true',
                        help='stop after the recording check')
    arguments = parser.parse_args(argv)
    lab = lab or Lab(os.environ.get('PIPELINE_IMAGE', 'demo-pipeline'),
                     os.environ.get('TOOL_IMAGE', 'fault-diagnosis'))
    try:
        return _run_trial(arguments.scenario, arguments.out, lab, not arguments.no_diagnosis)
    except (InputError, LabError, TrialFailure, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Stopped.', file=sys.stderr)
        return 130


def _run_trial(scenario_id, out, lab, diagnose):
    scenarios = load_scenarios(Path(__file__).parent / 'scenarios')
    if scenario_id not in scenarios:
        raise InputError(f'unknown scenario {scenario_id}')
    scenario = scenarios[scenario_id]
    if 'injection' not in scenario:
        raise InputError(f'{scenario_id} has no injection yet, so it cannot be run')
    if diagnose and scenario['group'] == 'hard':
        raise InputError(f'{scenario_id} is a hard scenario, and no diagnoser may run on those '
                         'before the freeze: use --no-diagnosis')
    log_path = out / 'trials.json'
    if log_path.exists():
        read_trials(log_path, scenarios)  # refuse a damaged log now, not after the trial
    log = TrialLog(log_path)
    if log.excludes(scenario_id):
        raise InputError(f'{log_path} excludes {scenario_id}')

    # A valid recording is never replaced because its diagnosis failed.
    entry = next((r for r in log.recordings(scenario_id)
                  if diagnose and not (out / 'diagnoses' / r['id']).exists()), None)
    if entry is None and len(log.recordings(scenario_id)) >= log.planned:
        raise InputError(f'{log_path} already has all {log.planned} trials of {scenario_id}')
    lab.check_images()
    if entry is None:
        recording = _valid_recording(scenario, log, lab)
        if recording is None:
            print(f'{scenario_id} is broken: {ATTEMPTS} trials in a row were discarded.',
                  file=sys.stderr)
            return 1
        entry = _save(recording, scenario_id, out, log)
    if not diagnose:
        print(f'{scenario_id} trial {entry["trial"]}: injected and recorded, not diagnosed')
        _say(f'Saved in {out} as recording {entry["id"]}')
        return 0

    _say(f'Diagnosing recording {entry["id"]}...')
    folder = out / 'diagnoses' / entry['id']
    lab.diagnose((out / 'recordings' / f'{entry["id"]}.json').read_bytes(), folder)
    _print_score(scenario, entry['trial'], folder, read_trials(log_path, scenarios), scenarios)
    _say(f'Saved in {out}')
    return 0


def _valid_recording(scenario, log, lab):
    """Return the first valid recording, or None if every attempt was discarded."""
    for attempt in range(1, ATTEMPTS + 1):
        _say(f'{scenario["id"]}, attempt {attempt} of {ATTEMPTS}')
        try:
            return _record_once(scenario, lab)
        except TrialFailure as failure:
            log.add_discarded(scenario['id'], str(failure))
            _say(f'Discarded: {failure}')
    return None


def _record_once(scenario, lab):
    """Return a valid recording, or raise TrialFailure."""
    _say('Checking a healthy pipeline...')
    try:
        lab.check_healthy_pipeline()
    except TrialFailure as failure:
        raise TrialFailure(f'healthy launch: {failure}') from failure
    _say('Launching the scenario and recording it...')
    injection = Injection(**scenario['injection'])
    observed = lab.observe(injection)
    check_trial(observed, injection.processes(NODES), scenario['recording_check'])
    return observed.recording


def _save(recording, scenario_id, out, log):
    """Save a recording under a random ID, and return its entry in the log."""
    recording_id = uuid.uuid4().hex
    path = out / 'recordings' / f'{recording_id}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(recording)
    return log.add_recording(recording_id, hashlib.sha256(recording).hexdigest(), scenario_id)


def _print_score(scenario, trial, folder, trials, scenarios):
    key = scenario['id'], trial, VARIANT
    diagnoses = read_run('local', folder, trials, scenarios)
    if key not in diagnoses:
        raise InputError(f'{folder} has no {VARIANT} report')
    print(f'{scenario["id"]} trial {trial}, {VARIANT}: {diagnoses[key].mark.kind}')
    for path in folder.rglob('report.json'):
        report = json.loads(path.read_text(encoding='utf-8'))
        if report['variant'] == VARIANT:
            answer = report['answer']
            print(f'  Answer: {answer["outcome"]}{_list_causes(answer["root_causes"])}')
    print(f'  Truth:  {"fault" if scenario["root_causes"] else "no fault"}'
          f'{_list_causes(scenario["root_causes"])}')


def _list_causes(causes):
    return ''.join(f', {c["fault_type"]} at {c["location"]}'
                   + (f' on {c["topic"]}' if c.get('topic') else '') for c in causes)


def _say(text):
    print(text, file=sys.stderr, flush=True)


if __name__ == '__main__':
    sys.exit(main())
