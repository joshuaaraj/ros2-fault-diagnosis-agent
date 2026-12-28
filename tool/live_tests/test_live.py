"""
The tool's container watches a real pipeline container.

Needs the images `demo-pipeline` and `fault-diagnosis`.
"""
import json
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
MANIFEST = ROOT / 'pipeline' / 'manifest.yaml'
NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']
LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']
RECORDER = '/fault_diagnosis_recorder'

EXTRA_NODES = """
import rclpy
from std_msgs.msg import String
rclpy.init()
extra = rclpy.create_node('extra')
hidden = rclpy.create_node('_hidden')
publisher = extra.create_publisher(String, '/extra_topic', 1)
rclpy.spin(extra)
"""


def docker(*command, **options):
    return subprocess.run(['docker', *command], capture_output=True, text=True, **options)


class Target:
    """A running pipeline, and the tool pointed at it."""

    def __init__(self, out, *launch_arguments):
        self.name = f'live-test-{uuid.uuid4().hex[:8]}'
        self.out = out
        docker('run', '-d', '--init', '--name', self.name, '--network', 'none',
               '--ipc', 'shareable', 'demo-pipeline',
               *(LAUNCH + list(launch_arguments) if launch_arguments else []), check=True)

    def exec(self, *command, **options):
        return docker('exec', '-i', self.name, '/ros_entrypoint.sh', *command, **options)

    def wait_until_up(self):
        deadline = time.monotonic() + 30
        while not set(NODES) <= set(self.exec(
                'ros2', 'node', 'list', '--no-daemon', '--spin-time', '2').stdout.split()):
            assert time.monotonic() < deadline, 'the pipeline did not start'

    def start_tool(self, *arguments, manifest=MANIFEST):
        return subprocess.Popen(
            ['docker', 'run', '--rm', '--init',
             '--network', f'container:{self.name}', '--ipc', f'container:{self.name}',
             '-v', f'{manifest}:/work/manifest.yaml:ro', '-v', f'{self.out}:/work/runs',
             'fault-diagnosis', *arguments],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def run_tool(self, *arguments, **options):
        process = self.start_tool(*arguments, **options)
        out, err = process.communicate(timeout=90)
        return process.returncode, out, err

    def latest(self, pattern):
        path = max(self.out.glob(pattern), key=lambda path: path.stat().st_mtime_ns)
        return path, json.loads(path.read_text())


@pytest.fixture
def target(tmp_path, request):
    """The healthy pipeline, or one with the launch argument given by `launched_with`."""
    target = Target(tmp_path, *getattr(request, 'param', ()))
    try:
        target.wait_until_up()
        yield target
    finally:
        docker('rm', '-f', target.name)


def launched_with(argument):
    return pytest.mark.parametrize('target', [[argument]], indirect=True, ids=[''])


def test_healthy_pipeline_has_no_fault(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    assert out.startswith('No fault found.')
    assert 'Checks: 0 failed, 23 passed' in out
    _, healthy = target.latest('recordings/*.json')
    assert healthy['nodes'] == NODES
    assert healthy['changes'] == []
    (camera,) = [e for e in healthy['endpoints']
                 if (e['kind'], e['topic']) == ('publisher', '/camera/image')]
    assert camera['node'] == '/camera_driver'
    assert camera['type'] == 'sensor_msgs/msg/Image'
    assert (camera['qos']['reliability'], camera['qos']['durability']) == (
        'best_effort', 'volatile')


def test_killed_camera_is_named_as_a_dead_node(target):
    # Kill it as a crash would: it says no goodbye, so it stays in the graph for a while.
    target.exec('pkill', '-9', 'camera_driver', check=True)
    time.sleep(20)
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    assert out.startswith('Diagnosed: /camera_driver is a dead node.')
    path, live = target.latest('diagnoses/*/report.json')
    assert [c['location'] for c in live['answer']['root_causes']] == ['/camera_driver']
    assert path.owner() == target.out.owner()

    # Diagnose the saved recording again on this machine, which needs no ROS.
    recording, _ = target.latest('recordings/*.json')
    again = subprocess.run(
        [sys.executable, '-m', 'fault_diagnosis', 'diagnose', str(recording),
         '--manifest', str(MANIFEST), '--out', str(target.out)],
        capture_output=True, text=True)
    assert again.stdout == out, again.stderr
    _, offline = target.latest('diagnoses/*/report.json')
    assert offline['report_id'] != live['report_id']
    for field in ('answer', 'rules_answer', 'measurements'):
        assert offline[field] == live[field]


def assert_detector_is_blamed(target, fault_type, *quotes):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    _, report = target.latest('diagnoses/*/report.json')
    assert report['answer']['outcome'] == 'diagnosed', out
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['topic'], cause['label']) == (
        fault_type, '/object_detector', '/camera/image', 'confirmed')
    for quote in quotes:
        assert quote in out


@launched_with('object_detector_args:='
               '-p qos_overrides./camera/image.subscription.reliability:=reliable')
def test_detector_asking_for_reliable_images_is_a_qos_mismatch(target):
    assert_detector_is_blamed(
        target, 'qos_mismatch',
        'Diagnosed: /object_detector has a QoS mismatch on /camera/image.',
        'manifest: topics./camera/image.reliability: best_effort')


@launched_with('object_detector_args:='
               '-p qos_overrides./camera/image.subscription.durability:=transient_local')
def test_detector_asking_for_stored_images_is_a_qos_mismatch(target):
    assert_detector_is_blamed(
        target, 'qos_mismatch',
        'Diagnosed: /object_detector has a QoS mismatch on /camera/image.',
        'manifest: topics./camera/image.durability: volatile')


@launched_with('object_detector_args:=-r /camera/image:=/other/image')
def test_detector_on_a_wrong_topic_is_a_wrong_remap(target):
    assert_detector_is_blamed(
        target, 'wrong_remap',
        '/object_detector subscribes to /other/image instead of /camera/image')


def test_recorder_leaves_no_trace_and_hides_nobody_else(target):
    process = target.start_tool('run', '--manifest', 'manifest.yaml')
    time.sleep(8)
    # The recorder is now inside its window.
    seen = target.exec('ros2', 'node', 'info', '--no-daemon', '--spin-time', '2', RECORDER).stdout
    extra = subprocess.Popen(
        ['docker', 'exec', '-i', target.name, '/ros_entrypoint.sh', 'python3', '-c', EXTRA_NODES])
    out, err = process.communicate(timeout=90)
    assert process.returncode == 0, err
    extra.kill()

    assert RECORDER in seen
    names = [line.split(':')[0].strip() for line in seen.splitlines() if ': ' in line]
    assert all(name.startswith(RECORDER + '/') for name in names), seen
    assert 'srv' not in seen

    assert out.startswith('No fault found.')
    _, recording = target.latest('recordings/*.json')
    assert recording['nodes'] == sorted([*NODES, '/_hidden', '/extra'])
    assert RECORDER not in json.dumps(recording)
    appeared = {
        c['node'] for c in recording['changes'] if c['change'] == 'appeared' and 'node' in c}
    assert {'/_hidden', '/extra'} <= appeared
    _, report = target.latest('diagnoses/*/report.json')
    assert report['notes']['unlisted_nodes'] == ['/_hidden', '/extra']
    assert report['notes']['unlisted_topics'] == ['/extra_topic', '/robot_description']


def test_bad_manifest_stops_before_recording(target, tmp_path):
    bad = tmp_path / 'bad.yaml'
    bad.write_text('nodez: [/camera_driver]')
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml', manifest=bad)
    assert code == 2 and out == ''
    assert 'nodez' in err
    assert not (tmp_path / 'recordings').exists()
