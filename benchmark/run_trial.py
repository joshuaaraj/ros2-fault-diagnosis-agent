#!/usr/bin/env python3
"""Run one trial of a scenario: launch, inject, record, check, diagnose and score it."""
import argparse
import hashlib
import json
import os
import sys
import uuid
from pathlib import Path

from harness.checks import why_invalid
from harness.lab import NODES, Lab, LabError, SetupFailure
from harness.log import TrialLog
from scorer.inputs import InputError, read_run, read_trials
from scorer.scenarios import load_scenarios

ATTEMPTS = 3
VARIANT = 'rules-only'


def main(argv=None, lab=None):
    """Return 0 if a trial was scored, right or wrong, 1 if the scenario is broken, 2 on errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('scenario', help='such as B5')
    parser.add_argument('--out', type=Path, default=Path('runs/benchmark'), metavar='FOLDER',
                        help='where everything is saved; a second trial of a scenario is added '
                             'to the first (default: runs/benchmark)')
    arguments = parser.parse_args(argv)
    lab = lab or Lab(os.environ.get('PIPELINE_IMAGE', 'demo-pipeline'),
                     os.environ.get('TOOL_IMAGE', 'fault-diagnosis'))
    try:
        return _run(arguments.scenario, arguments.out, lab)
    except (InputError, LabError, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Stopped.', file=sys.stderr)
        return 130


def _run(scenario_id, out, lab):
    scenarios = load_scenarios(Path(__file__).parent / 'scenarios')
    if scenario_id not in scenarios:
        raise InputError(f'unknown scenario {scenario_id}')
    scenario = scenarios[scenario_id]
    if 'injection' not in scenario:
        raise InputError(f'{scenario_id} has no injection yet, so it cannot be run')
    log_path = out / 'trials.json'
    if log_path.exists():
        read_trials(log_path, scenarios)  # refuse a damaged log now, not after the trial
    log = TrialLog(log_path)
    trial = log.next_trial(scenario_id)
    if trial is None:
        raise InputError(f'{log_path} already has all 5 trials of {scenario_id}')
    lab.check_images()

    recording = _valid_recording(scenario, log, lab)
    if recording is None:
        print(f'{scenario_id} is broken: {ATTEMPTS} trials in a row were discarded.',
              file=sys.stderr)
        return 1
    recording_id = uuid.uuid4().hex
    path = out / 'recordings' / f'{recording_id}.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(recording)
    log.add_recording(recording_id, hashlib.sha256(recording).hexdigest(), scenario_id, trial)

    _say('Diagnosing...')
    folder = out / 'diagnoses' / recording_id
    lab.diagnose(recording, folder)
    diagnoses = read_run('local', folder, read_trials(log_path, scenarios), scenarios)
    if (scenario_id, trial, VARIANT) not in diagnoses:
        raise InputError(f'{folder} has no {VARIANT} report')
    print(f'{scenario_id} trial {trial}, {VARIANT}: '
          f'{diagnoses[scenario_id, trial, VARIANT].mark.kind}')
    for report in folder.rglob('report.json'):
        answer = json.loads(report.read_text(encoding='utf-8'))['answer']
        print(f'  Answer: {answer["outcome"]}{_causes(answer["root_causes"])}')
    print(f'  Truth:  {"fault" if scenario["root_causes"] else "no fault"}'
          f'{_causes(scenario["root_causes"])}')
    _say(f'Saved in {out}, recording {recording_id}')
    return 0


def _valid_recording(scenario, log, lab):
    """Return the first valid recording, or None if every attempt was discarded."""
    for attempt in range(1, ATTEMPTS + 1):
        _say(f'{scenario["id"]}, attempt {attempt} of {ATTEMPTS}')
        recording, reason = _attempt(scenario, lab)
        if reason is None:
            return recording
        log.add_discarded(scenario['id'], reason)
        _say(f'Discarded: {reason}')
    return None


def _attempt(scenario, lab):
    """Return a recording and None, or None and why the trial must be discarded."""
    _say('Checking a healthy pipeline...')
    try:
        lab.check_healthy_pipeline()
    except SetupFailure as failure:
        return None, f'healthy launch: {failure}'
    _say('Launching the scenario and recording it...')
    kill = scenario['injection'].get('kill')
    try:
        observed = lab.observe(kill)
    except SetupFailure as failure:
        return None, f'scenario launch: {failure}'
    # Each node of the pipeline is a process of the same name.
    expected = {node.lstrip('/') for node in NODES} - {kill}
    reason = why_invalid(observed, expected, scenario['recording_check'])
    return (None, reason) if reason else (observed.recording, None)


def _causes(causes):
    return ''.join(f', {c["fault_type"]} at {c["location"]}'
                   + (f' on {c["topic"]}' if c.get('topic') else '') for c in causes)


def _say(text):
    print(text, file=sys.stderr, flush=True)


if __name__ == '__main__':
    sys.exit(main())
