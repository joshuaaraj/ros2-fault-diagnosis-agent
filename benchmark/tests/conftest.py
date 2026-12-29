"""Saved reports for a whole benchmark, scored through the command line."""
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from score import main
from scorer.scenarios import load_scenarios

SCENARIOS = load_scenarios(Path(__file__).parents[1] / 'scenarios')
FAULTY = [s for s in SCENARIOS if s[0] in 'BH']
VARIANTS = ('rules-only', 'hybrid', 'LLM-only')


def cause(fault_type, location, topic=None):
    return {'fault_type': fault_type, 'location': location, 'topic': topic}


def answer(*causes, outcome=None, fallback_reason=None):
    outcome = outcome or ('diagnosed' if causes else 'no fault found')
    return {'outcome': outcome, 'root_causes': list(causes), 'unexplained_violations': [],
            'source': 'rules', 'fallback_reason': fallback_reason}


NOTHING = answer()
DONT_KNOW = answer(outcome="I don't know")
NO_ANSWER = answer(outcome='no answer')
WRONG = answer(cause('dead_node', '/robot_state_publisher'))


def right(scenario):
    return answer(*(cause(c['fault_type'], c['location'], c.get('topic'))
                    for c in SCENARIOS[scenario]['root_causes']))


def recording_id(scenario, trial):
    return hashlib.sha256(f'{scenario}/{trial}'.encode()).hexdigest()


def tables(printed):
    """Return {heading: {first cell: {column: cell}}}."""
    found, heading, header = {}, None, None
    for line in printed.splitlines():
        if line.startswith('#'):
            heading, header = line.lstrip('# '), None
        elif line.startswith('|'):
            cells = [c.strip() for c in line.strip('|').split('|')]
            if header is None:
                header = cells
            elif not cells[0].startswith('---'):
                found.setdefault(heading, {})[cells[0]] = dict(zip(header, cells))
    return found


@pytest.fixture
def score(tmp_path, capsys):
    """Save a complete benchmark, except for what the test changes, and score it.

    Each run maps (scenario, variant) to one answer for every trial, or to a list with one per
    trial, where None leaves that report out. Whatever isn't mentioned is answered correctly.
    """
    def score(local=None, reference=None, no_manifest=None, *, trials=5, llm=None,
              edit_trials=None, edit_report=None):
        log = {
            'trials_per_scenario': trials,
            'recordings': [{'sha256': recording_id(s, t), 'scenario': s, 'trial': t}
                           for s in SCENARIOS for t in range(1, trials + 1)],
            'excluded_scenarios': [], 'discarded_trials': [], 'setup_reruns': [],
        }
        if edit_trials:
            edit_trials(log)
        (tmp_path / 'trials.json').write_text(json.dumps(log))

        def save(run, answers, scenarios, variants, trials):
            for s in scenarios:
                for v in variants:
                    given = answers.get((s, v), right(s))
                    given = given if isinstance(given, list) else [given] * trials
                    for t, a in enumerate(given, 1):
                        if a is None:
                            continue
                        report = {
                            'schema_version': 1, 'report_id': f'{s}-{v}-{t}', 'variant': v,
                            'recording': {'path': 'x.json', 'sha256': recording_id(s, t)},
                            'manifest': None if run == 'no-manifest' else {'path': 'm.yaml'},
                            'answer': a, 'llm': None if v == 'rules-only' else llm,
                        }
                        if edit_report:
                            edit_report(run, s, v, t, report)
                        folder = tmp_path / run / report['report_id']
                        folder.mkdir(parents=True)
                        (folder / 'report.json').write_text(json.dumps(report))

        arguments = ['--trials', str(tmp_path / 'trials.json'), '--local', str(tmp_path / 'local')]
        save('local', local or {}, SCENARIOS, VARIANTS, trials)
        if reference is not None:
            save('reference', reference, SCENARIOS, VARIANTS[1:], 1)
            arguments += ['--reference', str(tmp_path / 'reference')]
        if no_manifest is not None:
            save('no-manifest', no_manifest, [s for s in SCENARIOS if s[0] in 'BN'], VARIANTS, 1)
            arguments += ['--no-manifest', str(tmp_path / 'no-manifest')]
        code = main(arguments)
        printed = capsys.readouterr()
        return SimpleNamespace(code=code, out=printed.out, err=printed.err,
                               tables=tables(printed.out))
    return score
