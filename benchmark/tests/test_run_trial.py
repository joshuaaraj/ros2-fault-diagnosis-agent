"""The trial command, with Docker replaced by a fake. `live_tests/` runs it for real."""
import hashlib
import json

import pytest

from conftest import answer, cause
from harness.lab import LabError, Observed, TrialFailure
from run_trial import main
from score import main as score_main

NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']
PROCESSES = {node.lstrip('/') for node in NODES}
CAMERA_IS_DEAD = answer(cause('dead_node', '/camera_driver'))


def recording(*nodes):
    """A new recording that shows these nodes. No two are the same, as in reality."""
    recording.made += 1
    return json.dumps({'nodes': list(nodes), 'started_at': recording.made}).encode()


recording.made = 0


def without(name):
    return [node for node in NODES if node != name]


def killed(kill):
    """What a trial sees if the kill works, or if there is none."""
    return Observed(recording(*without(f'/{kill}')), PROCESSES - {kill})


class FakeLab:
    """Stands in for Docker. `trials` says what each scenario launch gives, then `killed`."""

    def __init__(self, *trials, healthy=(), says=CAMERA_IS_DEAD):
        self.trials, self.healthy, self.says = list(trials), list(healthy), says
        self.kills, self.diagnosed = [], []

    def check_images(self):
        pass

    def check_healthy_pipeline(self):
        failure = self.healthy.pop(0) if self.healthy else None
        if failure:
            raise TrialFailure(failure)

    def observe(self, kill):
        self.kills.append(kill)
        return self.trials.pop(0) if self.trials else killed(kill)

    def diagnose(self, content, folder):
        self.diagnosed.append(content)
        saved = folder / '20260101T000000Z-abcd'
        saved.mkdir(parents=True)
        (saved / 'report.json').write_text(json.dumps({
            'variant': 'rules-only', 'manifest': {'path': 'manifest.yaml'}, 'answer': self.says,
            'recording': {'path': 'recording.json',
                          'sha256': hashlib.sha256(content).hexdigest()},
            'llm': None}))


@pytest.fixture
def run(tmp_path, capsys):
    def run(scenario, lab):
        code = main([scenario, '--out', str(tmp_path)], lab=lab)
        run.log = (json.loads((tmp_path / 'trials.json').read_text())
                   if (tmp_path / 'trials.json').exists() else None)
        return code, *capsys.readouterr()
    return run


def test_a_correct_diagnosis_of_the_killed_camera(run, tmp_path):
    lab = FakeLab()
    code, out, err = run('B5', lab)
    assert code == 0, err
    assert lab.kills == ['camera_driver']
    assert 'B5 trial 1, rules-only: correct' in out
    assert 'dead_node at /camera_driver' in out

    # The recording's name doesn't say what it shows. Only the log does.
    (saved,) = (tmp_path / 'recordings').iterdir()
    assert saved.read_bytes() == lab.diagnosed[0]
    assert run.log['recordings'] == [{
        'id': saved.stem, 'sha256': hashlib.sha256(lab.diagnosed[0]).hexdigest(),
        'scenario': 'B5', 'trial': 1}]


def test_a_wrong_diagnosis_is_a_result_not_an_error(run):
    code, out, _ = run('B5', FakeLab(says=answer(cause('dead_node', '/grasp_planner'))))
    assert code == 0
    assert 'B5 trial 1, rules-only: wrong diagnosis' in out


def test_the_healthy_scenario_runs_without_a_kill(run):
    lab = FakeLab(says=answer())
    code, out, err = run('N1', lab)
    assert code == 0, err
    assert lab.kills == [None]
    assert 'N1 trial 1, rules-only: correct' in out


def test_the_scorer_reads_what_the_command_saves(run, tmp_path, capsys):
    run('B5', FakeLab(Observed(recording(*NODES), PROCESSES)))
    run('B5', FakeLab())
    run('N1', FakeLab(says=answer()))
    assert [(r['scenario'], r['trial']) for r in run.log['recordings']] == [
        ('B5', 1), ('B5', 2), ('N1', 1)]
    assert score_main(['--trials', str(tmp_path / 'trials.json'),
                       '--local', str(tmp_path / 'diagnoses')]) == 0
    printed = capsys.readouterr().out
    assert '| B5 | 2/2 incomplete |' in printed
    assert '| B5 | 1 |' in printed.split('## Discarded trials')[1]


DEAD_ARM = Observed(recording(*without('/camera_driver')),
                    PROCESSES - {'camera_driver', 'arm_controller'})


@pytest.mark.parametrize('observed, reason', [
    pytest.param(Observed(recording(*NODES), PROCESSES), '/camera_driver', id='no fault'),
    pytest.param(DEAD_ARM, 'arm_controller', id='another process died'),
    # Then the absence of the camera shows nothing.
    pytest.param(Observed(recording(), PROCESSES - {'camera_driver'}), 'no nodes',
                 id='recorder saw nothing'),
])
def test_an_invalid_trial_is_discarded_logged_and_retried(run, tmp_path, observed, reason):
    lab = FakeLab(observed)
    code, out, err = run('B5', lab)
    assert code == 0
    (discarded,) = run.log['discarded_trials']
    assert discarded['scenario'] == 'B5'
    assert reason in discarded['reason']
    assert discarded['reason'] in err
    # The retry is the scenario's first valid trial, and only it was diagnosed.
    assert 'B5 trial 1, rules-only: correct' in out
    assert len(lab.diagnosed) == len(list((tmp_path / 'recordings').iterdir())) == 1
    assert observed.recording not in lab.diagnosed


def test_a_failed_healthy_launch_discards_the_trial_before_the_scenario_is_launched(run):
    lab = FakeLab(healthy=['/camera/image was too slow'])
    code, _, _ = run('B5', lab)
    assert code == 0
    assert run.log['discarded_trials'] == [
        {'scenario': 'B5', 'reason': 'healthy launch: /camera/image was too slow'}]
    assert len(lab.kills) == 1


def test_a_scenario_is_broken_after_three_failures(run):
    lab = FakeLab(*[Observed(recording(*NODES), PROCESSES) for _ in range(3)])
    code, out, err = run('B5', lab)
    assert code == 1
    assert 'B5 is broken' in err
    assert out == ''
    assert len(lab.kills) == len(run.log['discarded_trials']) == 3
    assert run.log['recordings'] == lab.diagnosed == []


def test_a_healthy_scenario_that_looks_faulty_is_kept(run):
    """It is a real chance of a false alarm. Only its processes must all be alive."""
    lab = FakeLab(Observed(recording(*without('/camera_driver')), PROCESSES))
    code, out, _ = run('N1', lab)
    assert code == 0
    assert 'N1 trial 1, rules-only: false alarm' in out
    assert run.log['discarded_trials'] == []


@pytest.mark.parametrize('scenario, message', [
    ('B1', 'B1 has no injection yet'), ('B99', 'unknown scenario B99')])
def test_a_scenario_that_cannot_be_run(run, scenario, message):
    lab = FakeLab()
    code, _, err = run(scenario, lab)
    assert code == 2
    assert message in err
    assert lab.kills == []


def test_no_sixth_trial(run):
    for _ in range(5):
        assert run('N1', FakeLab(says=answer()))[0] == 0
    lab = FakeLab()
    code, _, err = run('N1', lab)
    assert code == 2
    assert 'all 5 trials' in err
    assert lab.kills == []


@pytest.mark.parametrize('failure', [LabError, TrialFailure])
def test_a_failed_diagnosis_is_repeated_on_the_same_recording(run, failure):
    def fail(content, folder):
        raise failure('docker went away')

    broken = FakeLab()
    broken.diagnose = fail
    code, _, err = run('B5', broken)
    assert code == 2  # not 1, which would blame the scenario
    assert 'docker went away' in err
    (entry,) = run.log['recordings']

    lab = FakeLab()
    code, out, _ = run('B5', lab)
    assert code == 0
    assert 'B5 trial 1, rules-only: correct' in out
    assert lab.kills == []
    assert [hashlib.sha256(c).hexdigest() for c in lab.diagnosed] == [entry['sha256']]
    assert run.log['recordings'] == [entry]


@pytest.mark.parametrize('change, message', [
    ({'excluded_scenarios': [{'scenario': 'N1', 'reason': 'cut'}]}, 'excludes N1'),
    ({'trials_per_scenario': 3}, 'all 3 trials')])
def test_the_logs_own_settings_are_followed(run, tmp_path, change, message):
    for _ in range(3):
        run('N1', FakeLab(says=answer()))
    (tmp_path / 'trials.json').write_text(json.dumps({**run.log, **change}))
    lab = FakeLab()
    code, _, err = run('N1', lab)
    assert code == 2
    assert message in err
    assert lab.kills == []
