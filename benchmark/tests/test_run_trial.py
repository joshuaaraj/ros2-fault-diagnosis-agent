"""The trial command, with Docker replaced by a fake. `live_tests/` runs it for real."""
import hashlib
import json

import pytest
from recordings import NODES, injected, recording

from conftest import SCENARIOS, answer, cause
from harness.lab import LabError, Observed, TrialFailure
from run_trial import main
from score import main as score_main

PROCESSES = {node.lstrip('/') for node in NODES}
CAMERA_IS_DEAD = answer(cause('dead_node', '/camera_driver'))


def without(name):
    return [node for node in NODES if node != name]


def killed(kill):
    """What a trial sees if the kill works, or if there is none."""
    return Observed(recording(nodes=without(f'/{kill}')), PROCESSES - {kill})


class FakeLab:
    """Stands in for Docker. `trials` says what each scenario launch gives, then `killed`."""

    def __init__(self, *trials, healthy=(), says=CAMERA_IS_DEAD):
        self.trials, self.healthy, self.says = list(trials), list(healthy), says
        self.injections, self.diagnosed = [], []

    def check_images(self):
        pass

    def check_healthy_pipeline(self):
        failure = self.healthy.pop(0) if self.healthy else None
        if failure:
            raise TrialFailure(failure)

    def observe(self, injection):
        self.injections.append(injection)
        return self.trials.pop(0) if self.trials else killed(injection.kill)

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
    def run(scenario, lab, *options):
        code = main([scenario, '--out', str(tmp_path), *options], lab=lab)
        run.log = (json.loads((tmp_path / 'trials.json').read_text())
                   if (tmp_path / 'trials.json').exists() else None)
        return code, *capsys.readouterr()
    return run


def test_a_correct_diagnosis_of_the_killed_camera(run, tmp_path):
    lab = FakeLab()
    code, out, err = run('B5', lab)
    assert code == 0, err
    assert [i.kill for i in lab.injections] == ['camera_driver']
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
    assert [i.kill for i in lab.injections] == [None]
    assert 'N1 trial 1, rules-only: correct' in out


def test_the_scorer_reads_what_the_command_saves(run, tmp_path, capsys):
    run('B5', FakeLab(Observed(recording(), PROCESSES)))
    run('B5', FakeLab())
    run('N1', FakeLab(says=answer()))
    assert [(r['scenario'], r['trial']) for r in run.log['recordings']] == [
        ('B5', 1), ('B5', 2), ('N1', 1)]
    assert score_main(['--trials', str(tmp_path / 'trials.json'),
                       '--local', str(tmp_path / 'diagnoses')]) == 0
    printed = capsys.readouterr().out
    assert '| B5 | 2/2 incomplete |' in printed
    assert '| B5 | 1 |' in printed.split('## Discarded trials')[1]


DEAD_ARM = Observed(recording(nodes=without('/camera_driver')),
                    PROCESSES - {'camera_driver', 'arm_controller'})


@pytest.mark.parametrize('observed, reason', [
    pytest.param(Observed(recording(), PROCESSES), '/camera_driver', id='no fault'),
    pytest.param(DEAD_ARM, 'arm_controller', id='another process died'),
    # Then the absence of the camera shows nothing.
    pytest.param(Observed(recording(nodes=[]), PROCESSES - {'camera_driver'}), 'no nodes',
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
    assert len(lab.injections) == 1


def test_a_scenario_is_broken_after_three_failures(run):
    lab = FakeLab(*[Observed(recording(), PROCESSES) for _ in range(3)])
    code, out, err = run('B5', lab)
    assert code == 1
    assert 'B5 is broken' in err
    assert out == ''
    assert len(lab.injections) == len(run.log['discarded_trials']) == 3
    assert run.log['recordings'] == lab.diagnosed == []


def test_a_healthy_scenario_that_looks_faulty_is_kept(run):
    """It is a real chance of a false alarm. Only its processes must all be alive."""
    lab = FakeLab(Observed(recording(nodes=without('/camera_driver')), PROCESSES))
    code, out, _ = run('N1', lab)
    assert code == 0
    assert 'N1 trial 1, rules-only: false alarm' in out
    assert run.log['discarded_trials'] == []


def test_an_unknown_scenario_is_refused(run):
    lab = FakeLab()
    code, _, err = run('B99', lab)
    assert code == 2
    assert 'unknown scenario B99' in err
    assert lab.injections == []


def test_no_sixth_trial(run):
    for _ in range(5):
        assert run('N1', FakeLab(says=answer()))[0] == 0
    lab = FakeLab()
    code, _, err = run('N1', lab)
    assert code == 2
    assert 'all 5 trials' in err
    assert lab.injections == []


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
    assert lab.injections == []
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
    assert lab.injections == []


def observed(content, scenario):
    alive = PROCESSES - {SCENARIOS[scenario]['injection'].get('kill')}
    return Observed(content, alive | ({'image_monitor'} if scenario == 'N2' else set()))


@pytest.mark.parametrize('scenario', SCENARIOS)
def test_a_recording_with_the_injected_change_is_kept(run, scenario):
    lab = FakeLab(observed(injected(scenario), scenario))
    code, _, err = run(scenario, lab, '--no-diagnosis')
    assert code == 0, err
    assert run.log['discarded_trials'] == []


@pytest.mark.parametrize('scenario', [s for s in SCENARIOS if s != 'N1'])
def test_a_healthy_recording_is_discarded(run, scenario):
    lab = FakeLab(*[observed(recording(), scenario) for _ in range(3)])
    code, _, err = run(scenario, lab, '--no-diagnosis')
    assert code == 1, err
    assert all(d['reason'].startswith('recording check: ') for d in run.log['discarded_trials'])


@pytest.mark.parametrize('scenario, still_healthy', [
    ('H3', '/camera/image'), ('H3', '/detections'), ('H4', '/camera/image'), ('H4', '/tf'),
    ('H5', '/joint_states'), ('H5', '/tf')])
def test_both_faults_of_a_scenario_must_be_there(run, scenario, still_healthy):
    content = json.loads(injected(scenario))
    content['topics'][still_healthy] = json.loads(recording())['topics'][still_healthy]
    lab = FakeLab(observed(json.dumps(content).encode(), scenario))
    lab.trials *= 3
    assert run(scenario, lab, '--no-diagnosis')[0] == 1


def _unlist(content):
    content['nodes'].remove('/camera_driver')
    del content['responding']['/camera_driver']


@pytest.mark.parametrize('change, reason', [
    pytest.param(_unlist, 'not there', id='no longer listed'),
    pytest.param(lambda c: c['responding'].update({'/camera_driver': True}), 'answered',
                 id='still answers'),
    # It then says nothing about the node.
    pytest.param(lambda c: c['responding'].update({'/camera_driver': None}), 'could not be asked',
                 id='not asked'),
    pytest.param(lambda c: c['topics'].update(json.loads(recording())['topics']), 'published',
                 id='still publishes'),
])
def test_a_hung_camera_must_be_listed_but_do_nothing(run, change, reason):
    content = json.loads(injected('H8'))
    change(content)
    lab = FakeLab(*[observed(json.dumps(content).encode(), 'H8')] * 3)
    assert run('H8', lab, '--no-diagnosis')[0] == 1
    assert reason in run.log['discarded_trials'][0]['reason']


def test_a_rate_is_not_misjudged_because_the_recorder_missed_messages(run):
    content = json.loads(injected('B7'))
    probed = content['topics']['/camera/image']
    probed['messages'] = probed['messages'][::3]
    lab = FakeLab(observed(json.dumps(content).encode(), 'B7'))
    assert run('B7', lab, '--no-diagnosis')[0] == 0
    assert run.log['discarded_trials'] == []


@pytest.mark.parametrize('scenario', ['N4', 'B7'])
def test_a_camera_that_stalls_for_a_while_is_kept(run, scenario):
    """At 27 Hz, it is the chance of a false alarm that the scenario is for."""
    content = json.loads(injected(scenario))
    messages = content['topics']['/camera/image']['messages']
    for late in messages[len(messages) // 2:]:
        late[0] += 5 * 10**9
        late[1] += 5 * 10**9
    lab = FakeLab(observed(json.dumps(content).encode(), scenario))
    assert run(scenario, lab, '--no-diagnosis')[0] == 0
    assert run.log['discarded_trials'] == []


def test_a_missed_transform_does_not_hide_how_rarely_a_frame_is_sent(run):
    content = json.loads(injected('B10'))
    probed = content['topics']['/tf']
    sent = [i for i, held in enumerate(probed['transforms']) if held[0][1] == 'panda_link1']
    assert len(sent) == 3
    del probed['messages'][sent[1]], probed['transforms'][sent[1]]
    lab = FakeLab(observed(json.dumps(content).encode(), 'B10'))
    assert run('B10', lab, '--no-diagnosis')[0] == 0
    assert run.log['discarded_trials'] == []


def test_the_extra_node_must_still_run(run):
    lab = FakeLab(*[Observed(injected('N2'), PROCESSES)] * 3)
    assert run('N2', lab)[0] == 1
    assert 'image_monitor' in run.log['discarded_trials'][0]['reason']


def test_a_hard_scenario_is_not_diagnosed(run):
    lab = FakeLab()
    code, _, err = run('H6', lab)
    assert code == 2
    assert '--no-diagnosis' in err
    assert lab.injections == lab.diagnosed == []

    lab = FakeLab(observed(injected('H6'), 'H6'))
    code, out, _ = run('H6', lab, '--no-diagnosis')
    assert code == 0
    assert 'H6 trial 1: injected and recorded, not diagnosed' in out
    assert lab.diagnosed == []

    # Not even as a recording that was left without its diagnosis.
    lab = FakeLab()
    assert run('H6', lab)[0] == 2
    assert lab.diagnosed == []


def test_without_a_diagnosis_each_run_records_a_new_trial(run):
    for _ in range(2):
        assert run('B5', FakeLab(), '--no-diagnosis')[0] == 0
    assert [r['trial'] for r in run.log['recordings']] == [1, 2]


@pytest.mark.parametrize('scenario, arguments', [
    ('B7', ['camera_driver_args:=-p frame_rate:=10.0']),
    ('B4', ['arm_controller_args:=-r /grasp_pose:=/target_pose']),
    ('H5', ['arm_controller_args:=-p publish_rate:=10.0',
            'robot_state_publisher_args:=-p publish_frequency:=0.2']),
    ('H7', ['object_detector_args:=-r __node:=vision_node']),
    ('H3', ['camera_driver_args:=-p frame_rate:=15.0']),
    ('H4', ['camera_driver_args:=-p frame_rate:=15.0']),
    ('B9', []),
    ('N1', []),
])
def test_what_the_pipeline_is_launched_with(run, scenario, arguments):
    lab = FakeLab(observed(injected(scenario), scenario))
    run(scenario, lab, '--no-diagnosis')
    assert lab.injections[0].launch_arguments() == arguments


@pytest.mark.parametrize('scenario, nodes', [
    ('B5', NODES),
    ('H7', ['/vision_node', *(n for n in NODES if n != '/object_detector')]),
    ('N2', [*NODES, '/image_monitor']),
])
def test_which_nodes_must_be_up_before_the_wait(run, scenario, nodes):
    lab = FakeLab(observed(injected(scenario), scenario))
    run(scenario, lab, '--no-diagnosis')
    assert lab.injections[0].nodes(NODES) == set(nodes)
