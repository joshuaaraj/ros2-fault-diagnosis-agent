"""Starts real containers from the `moveit-demo` and `fault-diagnosis-moveit` images."""
import json
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

MANIFEST = Path(__file__).parents[1] / 'manifest.yaml'
REMAP = ('ros2', 'launch', '/moveit/headless.launch.py',
         'remap:=robot_state_publisher:/joint_states:=/robot/joint_states')
READY = ('You can start planning now!', 'Configured and activated panda_hand_controller')
# Fast DDS forgets a killed node after 20 s.
FORGOTTEN_S = 22

CASES = {
    # Launch command, and the executable to kill.
    'healthy': ((), None),
    'wrong_remap': (REMAP, None),
    'dead_node': ((), 'robot_state_publisher'),
}


@pytest.fixture(scope='module')
def reports():
    """Return the report of each case. They don't share a network, so they can run together."""
    with ThreadPoolExecutor() as pool:
        return dict(zip(CASES, pool.map(lambda case: _diagnose(*case), CASES.values())))


def _diagnose(command, kill):
    name = f'moveit-test-{uuid.uuid4().hex[:8]}'
    try:
        _docker('run', '-d', '--init', '--name', name, '--network', 'none',
                '--ipc', 'shareable', 'moveit-demo', *command)
        _wait_until_ready(name)
        if kill:
            _docker('exec', name, 'pkill', '-9', '-f', f'lib/{kill}/{kill}')
            time.sleep(FORGOTTEN_S)
        # Print the saved report in place of the readable one, so that no file is left behind.
        return json.loads(_docker(
            'run', '--rm', '--init', '--network', f'container:{name}',
            '--ipc', f'container:{name}', '-v', f'{MANIFEST}:/work/manifest.yaml:ro',
            '--entrypoint', '/ros_entrypoint.sh', 'fault-diagnosis-moveit', 'bash', '-c',
            'python3 -m fault_diagnosis run --manifest manifest.yaml >&2 '
            '&& cat runs/diagnoses/*/report.json'))
    finally:
        subprocess.run(['docker', 'rm', '-f', name], stdout=subprocess.DEVNULL)


def _wait_until_ready(name):
    deadline = time.monotonic() + 60
    while True:
        logs = subprocess.run(['docker', 'logs', name], stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True).stdout
        if all(text in logs for text in READY):
            return
        assert time.monotonic() < deadline, logs
        time.sleep(0.5)


def _docker(*arguments):
    result = subprocess.run(['docker', *arguments], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    assert result.returncode == 0, result.stderr
    return result.stdout


def _causes(report):
    return [(c['fault_type'], c['location'], c['topic']) for c in report['answer']['root_causes']]


def test_a_healthy_demo_has_no_root_cause(reports):
    assert _causes(reports['healthy']) == []
    assert reports['healthy']['answer']['outcome'] == 'no fault found'


def test_a_remapped_subscriber_is_the_only_root_cause(reports):
    assert _causes(reports['wrong_remap']) == [
        ('wrong_remap', '/robot_state_publisher', '/joint_states')]
    assert reports['wrong_remap']['answer']['outcome'] == 'diagnosed'


def test_a_killed_node_is_the_only_root_cause(reports):
    assert _causes(reports['dead_node']) == [('dead_node', '/robot_state_publisher', None)]
    assert reports['dead_node']['answer']['outcome'] == 'diagnosed'
