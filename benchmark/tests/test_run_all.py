"""The whole benchmark's command, with Docker and the models replaced by fakes."""
import hashlib
import json
from collections import Counter
from types import SimpleNamespace

import pytest
from conftest import SCENARIOS, answer, cause, tables
from recordings import NODES, injected, recording

from harness import batch
from harness.injection import Injection
from harness.lab import LabError, Observed
from run_all import main
from run_trial import main as run_trial

SMALL = ('--scenarios', 'B5', 'B7', 'N1', '--trials', '2')
VARIANTS = ('rules-only', 'hybrid', 'LLM-only')


class Killed(BaseException):
    """Like SIGKILL, nothing in the command handles it."""


class FakeLab:
    """
    Stands in for Docker, the local model and the reference model.

    `fail` is called with every diagnoser, and returns why its LLM failed or None. `kill_at` is the
    number of the launch or diagnosis at which the command is killed.
    """

    def __init__(self, *, dollars=0.1, fail=lambda diagnoser: None, kill_at=None, broken=(),
                 **versions):
        self.dollars, self.fail, self.kill_at, self.broken = dollars, fail, kill_at, broken
        self.versions = {'tool_image': 'sha256:1', 'manifest': 'm', 'prompts': 'p',
                         'local_model_build': 'b', **versions}
        self.launched, self.diagnosed, self.owners = [], [], []
        self.steps = 0

    def _step(self):
        self.steps += 1
        if self.steps == self.kill_at:
            raise Killed

    def check_images(self):
        pass

    def take_over(self, run_id):
        self.owners.append(run_id)

    def code_versions(self):
        return {k: self.versions[k] for k in ('tool_image', 'manifest')}

    def prompt_version(self):
        return {'prompts': self.versions['prompts']}

    def local_model(self, name):
        return {'local_model': name, 'local_model_build': self.versions['local_model_build']}

    def prepare_reference_model(self, name):
        return {'reference_image': 'r'}

    def commit(self):
        return 'c0ffee'

    def check_healthy_pipeline(self):
        pass

    def observe(self, injection):
        self._step()
        scenario = next(s for s in SCENARIOS
                        if Injection(**SCENARIOS[s]['injection']) == injection)
        self.launched.append(scenario)
        content = recording() if scenario in self.broken else injected(scenario)
        return Observed(content, injection.processes(NODES))

    def diagnose(self, content, folder, diagnoser):
        self.diagnosed.append((hashlib.sha256(content).hexdigest(), diagnoser))
        saved = folder / '20260101T000000Z-abcd'
        saved.mkdir(parents=True)
        (saved / 'transcript.jsonl').write_text('')
        self._step()  # half of it is saved
        failed_by = None
        llm = None
        if diagnoser.model:
            failed_by = self.fail(diagnoser)
            hosted = diagnoser.model.startswith('claude')
            llm = {'time_s': 1, 'tokens': 10, 'tool_calls': 1, 'failed_by': failed_by,
                   'error': f'the {failed_by} failed' if failed_by else None,
                   'build': None if hosted else 'b',
                   'dollars': self.dollars if hosted else None,
                   'dollars_at_risk': 0.01 if hosted else None}
        said = answer(cause('dead_node', '/camera_driver'),
                      fallback_reason=llm and llm['error'])
        if failed_by and diagnoser.variant == 'LLM-only':
            said = answer(outcome='no answer')
        (saved / 'report.json').write_text(json.dumps({
            'variant': diagnoser.variant, 'answer': said, 'llm': llm,
            'manifest': {'path': 'manifest.yaml'} if diagnoser.manifest else None,
            'recording': {'sha256': hashlib.sha256(content).hexdigest()}}))


@pytest.fixture
def run(tmp_path, capsys, monkeypatch):
    waits = []
    monkeypatch.setattr(batch.time, 'sleep', waits.append)
    out = tmp_path / 'out'

    def run(lab, *options, folder=out):
        code = main(['--out', str(folder), '--spending', str(tmp_path / 'spending.json'),
                     *options], lab=lab)
        printed = capsys.readouterr()
        return SimpleNamespace(code=code, out=printed.out, err=printed.err,
                               tables=tables(printed.out))

    run.out, run.waits = out, waits
    run.spending = lambda: json.loads((tmp_path / 'spending.json').read_text())
    run.log = lambda: json.loads((out / 'trials.json').read_text())
    run.plan = lambda: json.loads((out / 'plan.json').read_text())
    return run


def reports(folder):
    """Return the recording and variant of each report in a folder."""
    found = [json.loads(p.read_text()) for p in folder.rglob('report.json')]
    return sorted((r['recording']['sha256'], r['variant']) for r in found)


def planned(run):
    """Return the recording and variant of each report that each of the three runs should have."""
    recorded = {(r['scenario'], r['trial']): r['sha256'] for r in run.log()['recordings']}
    first = {sha256 for (_, trial), sha256 in recorded.items() if trial == 1}
    return {'local': sorted((r, v) for r in recorded.values() for v in VARIANTS),
            'reference': sorted((r, v) for r in first for v in VARIANTS[1:]),
            'no-manifest': sorted((r, v) for r in first for v in VARIANTS)}


def test_a_small_run_is_complete_and_scored(run):
    lab = FakeLab()
    result = run(lab, *SMALL)
    assert result.code == 0, result.err
    assert Counter(lab.launched) == {'B5': 2, 'B7': 2, 'N1': 2}
    # Every variant's report for a trial has the same recording hash.
    for name, expected in planned(run).items():
        assert reports(run.out / name) == expected
    assert len(lab.diagnosed) == 6 * 3 + 3 * 2 + 3 * 3
    assert result.tables['Every scenario']['B5']['hybrid'] == '2/2 incomplete'
    assert 'No result sentence' in result.out
    assert '## Reference model' in result.out and '## Without a manifest' in result.out
    assert (run.out / 'results.md').read_text() == result.out


def test_which_diagnoser_gets_what(run):
    lab = FakeLab()
    run(lab, *SMALL)
    diagnosers = [d for _, d in lab.diagnosed]
    local = [d for d in diagnosers if d.model == 'qwen3.5:9b']
    assert len({d.seed for d in local}) == len(local) == 6 * 2 + 3 * 2
    saved = [j['seed'] for j in run.plan()['jobs'] if j['seed'] is not None]
    assert [d.seed for d in local] == saved
    hosted = [d for d in diagnosers if d.model == 'claude-opus-5-6']
    assert len(hosted) == 6
    assert all((d.seed, d.effort, d.max_dollars, d.manifest) == (None, 'high', 2, True)
               for d in hosted)
    assert all(d.model is None for d in diagnosers if d.variant == 'rules-only')
    assert sum(not d.manifest for d in diagnosers) == 9


def test_the_order_is_shuffled_but_saved(run, tmp_path):
    options = ('--scenarios', *(s for s in SCENARIOS if s[0] in 'BN'), '--skip', 'reference')
    lab = FakeLab()
    assert run(lab, *options).code == 0
    jobs = [j for j in run.plan()['jobs'] if j['run'] == 'local']
    assert lab.launched == [j['scenario'] for j in jobs[::3]]
    assert lab.launched != sorted(lab.launched, key=list(SCENARIOS).index)
    assert run.plan()['commit'] == 'c0ffee'
    assert len({tuple(j['variant'] for j in jobs[i:i + 3]) for i in range(0, len(jobs), 3)}) > 1
    other = FakeLab()
    run(other, *options, folder=tmp_path / 'other')
    assert other.launched != lab.launched


@pytest.mark.parametrize('kill_at', range(1, 6 + 18 + 6 + 9 + 1))
def test_a_killed_run_goes_on_without_repeating_anything(run, kill_at):
    first = FakeLab(kill_at=kill_at)
    with pytest.raises(Killed):
        run(first, *SMALL)
    recorded = run.log()['recordings']
    before = {p: p.read_bytes() for name in planned(run) for p in (run.out / name).rglob('*.json')}
    plan = run.plan()

    second = FakeLab()
    result = run(second, *SMALL)
    assert result.code == 0, result.err
    assert run.plan() == plan
    assert first.owners == second.owners == [plan['run_id']]
    assert run.log()['recordings'][:len(recorded)] == recorded
    assert len(run.log()['recordings']) == len(recorded) + len(second.launched) == 6
    assert all(p.read_bytes() == content for p, content in before.items())
    for name, expected in planned(run).items():
        assert reports(run.out / name) == expected
    # Only the diagnosis that was cut short is made twice.
    assert len(before) + len(second.diagnosed) == 33


def test_a_finished_run_is_only_scored_again(run):
    first = run(FakeLab(), *SMALL)
    lab = FakeLab()
    again = run(lab, *SMALL)
    assert (again.code, again.out) == (0, first.out)
    assert lab.launched == lab.diagnosed == []


def server_fails(times, variant):
    left = [times]

    def fail(diagnoser):
        if diagnoser.variant == variant and diagnoser.manifest and left[0]:
            left[0] -= 1
            return 'server'
        return None
    return fail


ONE = ('--scenarios', 'B5', '--trials', '1', '--skip', 'reference', 'no-manifest')


@pytest.mark.parametrize('variant', VARIANTS[1:])
@pytest.mark.parametrize('failures, reruns', [(1, 1), (2, 2), (3, 2)])
def test_a_failed_server_gets_two_reruns(run, variant, failures, reruns):
    lab = FakeLab(fail=server_fails(failures, variant))
    result = run(lab, *ONE)
    assert result.code == 0, result.err
    tried = [(sha, d) for sha, d in lab.diagnosed if d.variant == variant]
    assert len(tried) == 1 + reruns
    assert len(set(tried)) == 1  # the same recording and seed
    assert run.waits == list(batch.RERUN_WAITS_S[:reruns])

    logged = run.log()['setup_reruns']
    assert [(r['run'], r['variant']) for r in logged] == [('local', variant)] * reruns
    assert all(r['reason'] == 'the server failed' for r in logged)
    # Only the last one is scored. The others are kept elsewhere.
    assert len(reports(run.out / 'local')) == 3
    assert len(reports(run.out / 'unscored')) == reruns
    counts = result.tables['Secondary numbers: local model']
    assert counts['Setup reruns'][variant] == str(reruns)
    failed = failures > reruns
    assert counts['Fallbacks']['hybrid'] == str(int(failed and variant == 'hybrid'))
    assert counts['"No answer"']['LLM-only'] == str(int(failed and variant == 'LLM-only'))


def test_a_restart_does_not_grant_more_reruns(run):
    lab = FakeLab(fail=server_fails(9, 'hybrid'))
    step = lab._step

    def kill_in_the_third_try():
        step()
        if [d.variant for _, d in lab.diagnosed].count('hybrid') == 3:
            raise Killed
    lab._step = kill_in_the_third_try
    with pytest.raises(Killed):
        run(lab, *ONE)
    lab = FakeLab(fail=server_fails(9, 'hybrid'))
    assert run(lab, *ONE).code == 0
    assert [d.variant for _, d in lab.diagnosed].count('hybrid') == 1
    assert len(run.log()['setup_reruns']) == 2


def test_an_outage_stops_the_run_before_it_ruins_everything(run):
    lab = FakeLab(fail=lambda diagnoser: 'server')
    result = run(lab, *SMALL, '--skip', 'reference')
    assert result.code == 2
    assert '3 diagnoses in a row' in result.err
    kept = [r for r in reports(run.out / 'local') if r[1] != 'rules-only']
    assert len(kept) == 3
    # Those three count, as the rules say, and the others are made once the server works.
    lab = FakeLab()
    assert run(lab, *SMALL, '--skip', 'reference').code == 0
    assert reports(run.out / 'local') == planned(run)['local']
    assert not {(sha, d.variant) for sha, d in lab.diagnosed if d.manifest} & set(kept)


def test_server_failures_between_successes_do_not_stop_the_run(run):
    calls = []

    def every_second_diagnosis(diagnoser):
        if diagnoser not in calls:
            calls.append(diagnoser)
        return None if calls.index(diagnoser) % 2 else 'server'
    lab = FakeLab(fail=every_second_diagnosis)
    assert run(lab, *SMALL, '--skip', 'reference', 'no-manifest').code == 0
    assert len(run.log()['setup_reruns']) == 6 * 2


def test_other_failures_of_the_model_are_results(run):
    lab = FakeLab(fail=lambda diagnoser: 'model')
    assert run(lab, *ONE).code == 0
    assert len(lab.diagnosed) == 3
    assert run.log()['setup_reruns'] == []


REFERENCE = ('--scenarios', *(s for s in SCENARIOS if s[0] in 'BN'), '--trials', '1',
             '--skip', 'no-manifest')


def test_spending_stops_at_20_dollars(run):
    lab = FakeLab(dollars=1.89)  # and 0.01 at risk
    result = run(lab, *REFERENCE)
    assert result.code == 1
    caps = [d.max_dollars for _, d in lab.diagnosed if d.model == 'claude-opus-5-6']
    # The $1 that is left would not be a fair limit for another one.
    assert caps == [2] * 10
    assert sum(e['dollars'] for e in run.spending()) == pytest.approx(19)
    assert 'budget is used up' in result.err
    # The rest of the benchmark is not affected.
    assert len(reports(run.out / 'local')) == 14 * 3

    again = FakeLab()
    assert run(again, *REFERENCE).code == 1
    assert again.diagnosed == []


def test_the_reference_model_starts_with_what_would_be_cut_last(run):
    with pytest.raises(Killed):
        run(FakeLab(kill_at=1), '--frozen')
    order = [('LLM-only on base' if j['variant'] == 'LLM-only' and j['scenario'][0] == 'B'
              else j['variant']) for j in run.plan()['jobs'] if j['run'] == 'reference']
    assert order == ['hybrid'] * 22 + ['LLM-only'] * 12 + ['LLM-only on base'] * 10


def test_a_run_cannot_go_on_with_another_budget(run, tmp_path):
    run(FakeLab(), *SMALL)
    result = run(FakeLab(), *SMALL, '--spending', str(tmp_path / 'other.json'))
    assert result.code == 2
    assert 'spending was' in result.err


def test_a_diagnosis_that_hits_its_cap_is_a_result(run):
    options = ('--scenarios', 'B5', '--trials', '1', '--skip', 'no-manifest')
    lab = FakeLab(fail=lambda d: 'cap' if d.max_dollars else None)
    result = run(lab, *options)
    assert result.code == 0, result.err
    assert reports(run.out / 'reference') == planned(run)['reference']
    assert run.log()['setup_reruns'] == []
    assert ' B5 ' not in result.out.split('No report:')[1].splitlines()[0]
    lab = FakeLab()
    assert run(lab, *options).code == 0
    assert lab.diagnosed == []


def test_a_killed_paid_diagnosis_counts_with_its_cap(run):
    options = ('--scenarios', 'B5', '--trials', '1', '--skip', 'no-manifest')
    with pytest.raises(Killed):
        run(FakeLab(kill_at=1 + 3 + 1), *options)
    assert [e['dollars'] for e in run.spending()] == [2]
    assert run(FakeLab(), *options).code == 0
    assert [e['dollars'] for e in run.spending()] == [2, pytest.approx(0.11), pytest.approx(0.11)]


def test_a_damaged_record_of_the_spending_is_not_taken_for_an_unused_budget(run, tmp_path):
    (tmp_path / 'spending.json').write_text('[{"dollars": ')
    lab = FakeLab()
    result = run(lab, *SMALL)
    assert result.code == 2
    assert 'budget' in result.err
    assert lab.launched == []


def test_the_pilot_projects_the_full_cost(run):
    lab = FakeLab(dollars=0.24)  # and 0.01 at risk
    result = run(lab, '--pilot')
    assert result.code == 0, result.err
    assert all(SCENARIOS[s]['group'] == 'base' for s in lab.launched)
    assert [d.model for _, d in lab.diagnosed] == ['claude-opus-5-6'] * 6
    assert 'hybrid: 18 paid diagnoses at $0.250 = $4.50' in result.out
    assert 'LLM-only: 22 paid diagnoses at $0.250 = $5.50' in result.out
    assert 'Projected: $10.00, and $11.50 with the $1.50 spent so far.' in result.out
    assert 'fits the budget' in result.out

    # Cuts can be tried without paying again.
    lab = FakeLab()
    result = run(lab, '--pilot', '--cut-llm-only', 'base', '--exclude', 'H5=out of time')
    assert result.code == 0, result.err
    assert lab.diagnosed == []
    assert 'hybrid: 17 paid' in result.out and 'LLM-only: 11 paid' in result.out


def test_the_pilot_says_if_the_full_run_is_too_expensive(run):
    result = run(FakeLab(dollars=0.59), '--pilot')
    assert 'Projected: $24.00, and $27.60' in result.out
    assert 'is over the budget of $20' in result.out


def test_the_pilot_leaves_room_for_the_cap_of_the_last_diagnosis(run):
    # 6 + 40 diagnoses come to $19.78, but the last one could not start with $0.65 left.
    result = run(FakeLab(dollars=0.42), '--pilot')
    assert '$19.78 with the' in result.out
    assert 'is over the budget of $20' in result.out


def test_the_pilot_does_not_project_from_failed_diagnoses(run):
    result = run(FakeLab(fail=lambda d: 'server'), '--pilot', '--scenarios', 'B1')
    assert result.code == 2
    assert 'nothing to project from' in result.err


def test_the_pilot_and_the_run_share_one_budget(run, tmp_path):
    assert run(FakeLab(dollars=1.99), '--pilot', folder=tmp_path / 'pilot').code == 0
    lab = FakeLab(dollars=1.99)
    run(lab, *REFERENCE)
    assert sum(d.max_dollars is not None for _, d in lab.diagnosed) == 4
    assert sum(e['dollars'] for e in run.spending()) == pytest.approx(20)


@pytest.mark.parametrize('scenario', ['H1', 'N1'])
def test_the_pilot_uses_only_base_scenarios(run, scenario):
    lab = FakeLab()
    assert run(lab, '--pilot', '--frozen', '--scenarios', scenario).code == 2
    assert lab.launched == []


@pytest.mark.parametrize('version', ['tool_image', 'manifest', 'prompts', 'local_model_build'])
def test_a_changed_version_is_refused(run, version):
    with pytest.raises(Killed):
        run(FakeLab(kill_at=5), *SMALL)
    lab = FakeLab(**{version: 'new'})
    result = run(lab, *SMALL)
    assert result.code == 2
    assert version in result.err
    assert lab.launched == lab.diagnosed == lab.owners == []


def test_a_version_that_changes_during_the_run_stops_it(run):
    lab = FakeLab()
    diagnose = lab.diagnose

    def then_rebuild(*arguments):
        diagnose(*arguments)
        lab.versions['tool_image'] = 'new'
    lab.diagnose = then_rebuild
    result = run(lab, *SMALL)
    assert result.code == 2
    assert 'tool_image' in result.err
    assert len(lab.diagnosed) == 1


def test_changed_settings_are_refused(run):
    run(FakeLab(), *SMALL)
    result = run(FakeLab(), *SMALL, '--effort', 'medium')
    assert result.code == 2
    assert 'effort was high' in result.err


def test_cuts_are_declared_and_left_out(run):
    lab = FakeLab()
    result = run(lab, '--scenarios', *(s for s in SCENARIOS if s[0] in 'BN'), '--trials', '3',
                 '--cut-llm-only', 'base', '--skip', 'no-manifest',
                 '--exclude', 'B9=out of time')
    assert result.code == 0, result.err
    assert 'B9' not in lab.launched
    assert len(lab.launched) == 13 * 3
    assert run.log()['trials_per_scenario'] == 3
    assert run.log()['excluded_scenarios'] == [{'scenario': 'B9', 'reason': 'out of time'}]
    paid = Counter(d.variant for _, d in lab.diagnosed if d.max_dollars)
    assert paid == {'hybrid': 13, 'LLM-only': 4}
    assert not (run.out / 'no-manifest').exists()


@pytest.mark.parametrize('option', [
    ('--exclude', 'B9'), ('--exclude', 'B99=cut'), ('--scenarios', 'B99'),
    ('--scenarios', 'B5', '--exclude', 'B5=cut')])
def test_wrong_settings_are_refused(run, option):
    lab = FakeLab()
    assert run(lab, *SMALL, *option).code == 2
    assert lab.launched == []


def test_hard_scenarios_need_the_freeze(run):
    lab = FakeLab()
    result = run(lab)
    assert result.code == 2
    assert '--frozen' in result.err
    assert lab.launched == lab.diagnosed == []
    assert not run.out.exists()


def test_the_defaults_cover_the_whole_benchmark(run):
    # Its plan is enough. No hard scenario is launched or diagnosed.
    with pytest.raises(Killed):
        run(FakeLab(kill_at=1), '--frozen')
    assert run.log()['trials_per_scenario'] == 5
    assert Counter(j['run'] for j in run.plan()['jobs']) == {
        'local': 22 * 5 * 3, 'reference': 22 * 2, 'no-manifest': 14 * 3}


def test_a_broken_scenario_does_not_stop_the_others(run):
    lab = FakeLab(broken=['B5'])
    result = run(lab, *SMALL)
    assert result.code == 1
    assert Counter(lab.launched) == {'B5': 3, 'B7': 2, 'N1': 2}
    assert 'B5 is broken' in result.err
    assert 'B5: no recordings' in result.out
    assert len(run.log()['discarded_trials']) == 3
    assert run.log()['excluded_scenarios'] == []

    # Going on tries it again.
    lab = FakeLab()
    assert run(lab, *SMALL).code == 0
    assert lab.launched == ['B5'] * 2
    assert len(run.log()['discarded_trials']) == 3


def test_a_scenario_that_a_person_excludes_later_is_left_out(run):
    run(FakeLab(broken=['B5']), *SMALL)
    log = run.log()
    log['excluded_scenarios'] = [{'scenario': 'B5', 'reason': 'broken'}]
    (run.out / 'trials.json').write_text(json.dumps(log))
    lab = FakeLab()
    assert run(lab, *SMALL).code == 0
    assert lab.launched == []


def test_a_report_about_another_recording_stops_the_run(run):
    lab = FakeLab()
    diagnose = lab.diagnose
    lab.diagnose = lambda content, *rest: diagnose(b'other', *rest)
    result = run(lab, *ONE)
    assert result.code == 2
    assert reports(run.out / 'local') == []


def test_a_changed_recording_is_refused(run):
    with pytest.raises(Killed):
        run(FakeLab(kill_at=2), *ONE)
    (saved,) = (run.out / 'recordings').iterdir()
    saved.write_bytes(recording())
    result = run(FakeLab(), *ONE)
    assert result.code == 2
    assert 'not the one that was logged' in result.err


def test_two_commands_cannot_share_a_folder(run):
    lab, second = FakeLab(), []
    observe = lab.observe

    def start_another(injection):
        second.append(run(FakeLab(), *ONE))
        return observe(injection)
    lab.observe = start_another
    assert run(lab, *ONE).code == 0
    assert second[0].code == 2
    assert 'another command' in second[0].err


def test_single_trials_and_a_whole_run_do_not_mix(run, tmp_path, capsys):
    run(FakeLab(), *ONE)
    assert run_trial(['B5', '--out', str(run.out)], lab=FakeLab()) == 2
    single = tmp_path / 'single'
    assert run_trial(['B5', '--out', str(single), '--no-diagnosis'], lab=FakeLab()) == 0
    result = run(FakeLab(), *ONE, folder=single)
    assert result.code == 2
    assert 'single trials' in result.err


def test_a_tool_that_does_not_run_stops_the_run_until_it_is_fixed(run):
    lab = FakeLab()

    def fail(*arguments):
        raise LabError('no such image')
    lab.diagnose = fail
    result = run(lab, *ONE)
    assert result.code == 2
    assert 'no such image' in result.err
    assert run(FakeLab(), *ONE).code == 0
