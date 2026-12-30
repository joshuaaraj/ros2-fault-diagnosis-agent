#!/usr/bin/env python3
"""
Run the whole benchmark unattended and score it, or go on with a run that was interrupted.

To go on, give the same command again.
"""
import argparse
import os
import sys
from contextlib import ExitStack
from pathlib import Path

from harness.batch import LOCAL_MODEL, Batch
from harness.files import locked
from harness.lab import EFFORTS, REFERENCE_MODELS, Lab, LabError, TrialFailure
from harness.log import TRIALS_PER_SCENARIO, TrialLog
from harness.pilot import SCENARIOS as PILOT_SCENARIOS
from harness.pilot import project
from harness.plan import open_plan
from harness.spending import BUDGET, Spending
from harness.trial import say
from scorer.inputs import RUNS, InputError, read_run, read_trials
from scorer.results import render
from scorer.scenarios import load_scenarios

# The same file from every folder, or the budget would start again.
SPENDING = Path(__file__).resolve().parents[1] / 'runs' / 'spending.json'


def main(argv=None, lab=None):
    """
    Return 0 if everything was diagnosed, 1 if something is missing, 2 on errors, and 130 on
    Ctrl+C.
    """
    arguments = _parse(argv)
    lab = lab or Lab(os.environ.get('PIPELINE_IMAGE', 'demo-pipeline'),
                     os.environ.get('TOOL_IMAGE', 'fault-diagnosis'))
    try:
        return _run(arguments, lab)
    except (InputError, LabError, TrialFailure, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Stopped. The same command goes on from here.', file=sys.stderr)
        return 130


def _parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, metavar='FOLDER',
                        help='where everything is saved (default: runs/full, or runs/pilot)')
    parser.add_argument('--scenarios', nargs='+', metavar='ID',
                        help='run only these, such as B1 B5 N1 (default: all)')
    parser.add_argument('--trials', type=int, choices=(1, 2, 3, 5),
                        help='for each scenario (default: 5). With 1 or 2, there is no result '
                             'sentence')
    parser.add_argument('--exclude', action='append', default=[], metavar='ID=REASON',
                        help='cut a scenario and declare why. Can be repeated')
    parser.add_argument('--skip', nargs='+', choices=RUNS[1:], default=[],
                        help='leave out the reference model, or the run without a manifest')
    parser.add_argument('--reference-model', choices=REFERENCE_MODELS,
                        default=REFERENCE_MODELS[0], help='default: %(default)s')
    parser.add_argument('--effort', choices=EFFORTS, default=EFFORTS[0],
                        help='how much the reference model thinks (default: %(default)s)')
    parser.add_argument('--cut-llm-only', nargs='+', choices=('base', 'hard'), default=[],
                        help='leave out LLM-only with the reference model on these scenarios')
    parser.add_argument('--frozen', action='store_true',
                        help='confirm that the code is frozen, which the hard scenarios need')
    parser.add_argument('--pilot', action='store_true',
                        help='only make a few paid diagnoses of base scenarios (default: '
                             f'{" ".join(PILOT_SCENARIOS)}), and project the cost of a full run')
    parser.add_argument('--spending', type=Path, default=SPENDING, metavar='FILE',
                        help='what the reference model has cost in all pilots and runs, at most '
                             f'${BUDGET} (default: runs/spending.json in this repo)')
    arguments = parser.parse_args(argv)
    if arguments.pilot and (arguments.trials or arguments.skip):
        parser.error('--pilot accepts no --trials or --skip')
    arguments.out = arguments.out or Path('runs/pilot' if arguments.pilot else 'runs/full')
    return arguments


def _run(arguments, lab):
    scenarios = load_scenarios(Path(__file__).parent / 'scenarios')
    settings = _settings(arguments, scenarios)
    if arguments.pilot:
        # A full run, for the projection.
        full = {**settings, 'scenarios': list(scenarios)}
        settings = {**settings, 'runs': ['reference'], 'excluded': {}, 'cut_llm_only': []}
    _check_scenarios(settings, scenarios, arguments)

    out, paid = arguments.out, 'reference' in settings['runs']
    with ExitStack() as locks:
        locks.enter_context(locked(out / 'lock'))
        if paid:
            locks.enter_context(locked(arguments.spending.with_suffix('.lock')))
        spending = Spending(arguments.spending)
        plan, log = _open(out, settings, scenarios, lab, paid)
        lab.take_over(plan.run_id)
        batch = Batch(out, plan, scenarios, log, lab, spending)
        batch.carry_out()
        if paid:
            say(f'Spent on the reference model so far: ${spending.total:.2f} of ${BUDGET}')
        if arguments.pilot:
            reports = [r for r in map(batch.report, plan.jobs) if r]
            print(project(reports, full, scenarios, spending.total))
        else:
            _score(out, settings['runs'], scenarios)
        missing = batch.missing()
        if paid and missing and spending.cap() is None:
            say('The budget is used up, so no more paid diagnoses are made.')
    if missing:
        say(f'Missing: {len(missing)} of {len(plan.jobs)} diagnoses:')
        for job in missing:
            say(f'- {job}')
    return 1 if missing else 0


def _settings(arguments, scenarios):
    """Return what decides the plan. It is saved, and can't change when a run goes on."""
    excluded = {}
    for text in arguments.exclude:
        scenario, _, reason = text.partition('=')
        if not reason.strip():
            raise InputError(f'--exclude needs a reason, such as {scenario}="out of time"')
        excluded[scenario] = reason.strip()
    default = PILOT_SCENARIOS if arguments.pilot else scenarios
    return {
        'pilot': arguments.pilot,
        'scenarios': list(dict.fromkeys(arguments.scenarios or default)),
        'trials': 1 if arguments.pilot else arguments.trials or TRIALS_PER_SCENARIO,
        'excluded': excluded,
        'runs': [run for run in RUNS if run not in arguments.skip],
        'reference_model': arguments.reference_model,
        'effort': arguments.effort,
        'cut_llm_only': sorted(set(arguments.cut_llm_only)),
        'spending': str(arguments.spending.resolve()),
    }


def _check_scenarios(settings, scenarios, arguments):
    for scenario in [*settings['scenarios'], *(e.partition('=')[0] for e in arguments.exclude)]:
        if scenario not in scenarios:
            raise InputError(f'unknown scenario {scenario}')
    groups = {scenarios[s]['group'] for s in settings['scenarios']
              if s not in settings['excluded']}
    if not groups:
        raise InputError('there is no scenario left to run')
    if arguments.pilot and groups != {'base'}:
        raise InputError('a pilot may only use base scenarios')
    if 'hard' in groups and not arguments.frozen:
        raise InputError('no diagnoser may run on the hard scenarios before the freeze. After it, '
                         'add --frozen; until then, choose others with --scenarios')


def _open(out, settings, scenarios, lab, paid):
    """Return the plan and the trial log of a new run, or of the one in this folder."""
    plan_path, log_path = out / 'plan.json', out / 'trials.json'
    if log_path.exists():
        read_trials(log_path, scenarios)  # refuse a damaged log now, not at the end
    log = TrialLog(log_path)
    if plan_path.exists() and not log_path.exists():
        raise InputError(f'{plan_path} has lost its trials.json')
    if not plan_path.exists() and log.content['recordings']:
        raise InputError(f'{out} holds single trials, so it cannot hold a whole run too')
    lab.check_images()
    versions = {**lab.code_versions(), **lab.prompt_version()}
    if settings['runs'] != ['reference']:
        versions |= lab.local_model(LOCAL_MODEL)
    if paid:
        versions |= lab.prepare_reference_model(settings['reference_model'])
    if not plan_path.exists():
        # The scorer knows no fewer than 3.
        log.set_up(max(settings['trials'], 3), settings['excluded'])
    return open_plan(plan_path, settings, versions, scenarios, lab.commit()), log


def _score(out, runs, scenarios):
    trials = read_trials(out / 'trials.json', scenarios)
    diagnoses = {}
    for run in runs:
        (out / run).mkdir(exist_ok=True)
        diagnoses[run] = read_run(run, out / run, trials, scenarios)
    results = render(scenarios, trials, diagnoses)
    (out / 'results.md').write_text(results, encoding='utf-8')
    print(results, end='')
    say(f'Saved {out / "results.md"}')


if __name__ == '__main__':
    sys.exit(main())
