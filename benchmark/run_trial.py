#!/usr/bin/env python3
"""Run one trial of a scenario: launch, inject, record, check, diagnose and score it."""
import argparse
import json
import os
import sys
from pathlib import Path

from harness.lab import Lab, LabError, TrialFailure
from harness.log import TrialLog
from harness.trial import record_trial, recording_path, say
from scorer.inputs import InputError, read_run, read_trials
from scorer.scenarios import load_scenarios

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
    if diagnose and scenario['group'] == 'hard':
        raise InputError(f'{scenario_id} is a hard scenario, and no diagnoser may run on those '
                         'before the freeze: use --no-diagnosis')
    if (out / 'plan.json').exists():
        raise InputError(f'{out} holds a whole run, so a single trial needs another --out')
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
        entry = record_trial(scenario, out, log, lab)
        if entry is None:
            return 1
    if not diagnose:
        print(f'{scenario_id} trial {entry["trial"]}: injected and recorded, not diagnosed')
        say(f'Saved in {out} as recording {entry["id"]}')
        return 0

    say(f'Diagnosing recording {entry["id"]}...')
    folder = out / 'diagnoses' / entry['id']
    lab.diagnose(recording_path(out, entry['id']).read_bytes(), folder)
    _print_score(scenario, entry['trial'], folder, read_trials(log_path, scenarios), scenarios)
    say(f'Saved in {out}')
    return 0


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


if __name__ == '__main__':
    sys.exit(main())
