"""
The tool's container watches a real pipeline container.

Needs the images `demo-pipeline` and `fault-diagnosis`. PIPELINE_IMAGE and TOOL_IMAGE can name
others.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from statistics import median

import pytest

PIPELINE_IMAGE = os.environ.get('PIPELINE_IMAGE', 'demo-pipeline')
TOOL_IMAGE = os.environ.get('TOOL_IMAGE', 'fault-diagnosis')
ROOT = Path(__file__).parents[2]
MANIFEST = ROOT / 'pipeline' / 'manifest.yaml'
OBSERVER = ROOT / 'pipeline' / 'tests' / 'observe.py'
NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']
LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']
RECORDER = '/fault_diagnosis_recorder'

# Offers more services than a node does by itself, and says so if one is called that changes it.
LOGGING_NODE = """
import rclpy
from rcl_interfaces.msg import SetParametersResult
from std_srvs.srv import Trigger
rclpy.init()
node = rclpy.create_node('logging', namespace='extra')
node.declare_parameter('label', 'x' * 500)
node.declare_parameter('gains', [1.0, 2.5])

def called(what, answer):
    print('CALLED', what, flush=True)
    return answer

node.add_on_set_parameters_callback(
    lambda _: called('set_parameters', SetParametersResult(successful=True)))
node.create_service(Trigger, 'trigger', lambda _, answer: called('trigger', answer))
for i in range(390):
    node.get_logger().info(f'Starting {i}')
node.create_timer(1.0, lambda: node.get_logger().warning('Too hot'))
node.create_timer(5.0, lambda: node.get_logger().get_child('driver').error('No reply'))
print('READY', flush=True)
rclpy.spin(node)
"""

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


class Tool:
    """The running tool. Its output goes to files, so it never waits for the test to read it."""

    def __init__(self, *command):
        self.stdout, self.stderr = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        self.process = subprocess.Popen(command, stdout=self.stdout, stderr=self.stderr)

    def output(self):
        # Read without moving the position at which the tool writes.
        return tuple(os.pread(file.fileno(), os.fstat(file.fileno()).st_size, 0).decode()
                     for file in (self.stdout, self.stderr))

    def wait_until_it_says(self, text, timeout_s=60):
        deadline = time.monotonic() + timeout_s
        while True:
            code = self.process.poll()
            _, err = self.output()
            if text in err:
                return
            assert code is None, f'the tool exited with {code} before it said {text!r}:\n{err}'
            assert time.monotonic() < deadline, (
                f'the tool did not say {text!r} in {timeout_s} s, only:\n{err}')
            time.sleep(0.1)

    def finish(self, timeout_s=90):
        try:
            code = self.process.wait(timeout_s)
        except subprocess.TimeoutExpired:
            _, err = self.output()
            pytest.fail(f'the tool did not finish in {timeout_s} s:\n{err}')
        return code, *self.output()


class Target:
    """A running pipeline, and the tool pointed at it."""

    def __init__(self, out, *launch_arguments):
        self.name = f'live-test-{uuid.uuid4().hex[:8]}'
        self.out = out
        docker('run', '-d', '--init', '--name', self.name, '--network', 'none',
               '--ipc', 'shareable', PIPELINE_IMAGE,
               *(LAUNCH + list(launch_arguments) if launch_arguments else []), check=True)

    def exec(self, *command, **options):
        return docker('exec', '-i', self.name, '/ros_entrypoint.sh', *command, **options)

    def wait_until_up(self):
        deadline = time.monotonic() + 30
        while not set(NODES) <= set(self.exec(
                'ros2', 'node', 'list', '--no-daemon', '--spin-time', '2').stdout.split()):
            assert time.monotonic() < deadline, 'the pipeline did not start'

    def start_tool(self, *arguments, manifest=MANIFEST, share_ipc=True):
        return Tool(
            'docker', 'run', '--rm', '--init', '--name', f'{self.name}-tool',
            '--network', f'container:{self.name}',
            *(['--ipc', f'container:{self.name}'] if share_ipc else []),
            '-v', f'{manifest}:/work/manifest.yaml:ro', '-v', f'{self.out}:/work/runs',
            TOOL_IMAGE, *arguments)

    def run_tool(self, *arguments, **options):
        return self.start_tool(*arguments, **options).finish()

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
        docker('rm', '-f', target.name, f'{target.name}-tool')


MOVING_LINKS = {f'panda_link{i}' for i in range(1, 8)} | {'panda_leftfinger', 'panda_rightfinger'}


def launched_with(argument):
    return pytest.mark.parametrize('target', [[argument]], indirect=True, ids=[''])


HEALTHY_RATES = {
    '/camera/image': pytest.approx(30, rel=0.03),
    '/detections': pytest.approx(30, rel=0.03),
    '/grasp_pose': pytest.approx(30, rel=0.03),
    '/joint_states': pytest.approx(50, rel=0.03),
}


def rates(target):
    """Return the measured rates of the topics that have a minimum."""
    _, report = target.latest('diagnoses/*/report.json')
    return {r['topic']: r['rate_hz'] for r in report['rates'] if r['topic'] in HEALTHY_RATES}


def test_healthy_pipeline_has_no_fault(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    assert out.startswith('No fault found.')
    assert 'Checks: 0 failed, 53 passed' in out
    assert rates(target) == HEALTHY_RATES
    _, healthy = target.latest('recordings/*.json')
    assert healthy['nodes'] == NODES
    assert healthy['changes'] == []
    assert healthy['responding'] == dict.fromkeys(NODES, True)
    (camera,) = [e for e in healthy['endpoints']
                 if (e['kind'], e['topic']) == ('publisher', '/camera/image')]
    assert camera['node'] == '/camera_driver'
    assert camera['type'] == 'sensor_msgs/msg/Image'
    links = [transform for held in healthy['topics']['/tf']['transforms'] for transform in held]
    assert {child for _, child, *_ in links} == MOVING_LINKS | {'object'}
    assert {parent for parent, child, *_ in links if child == 'object'} == {'camera_optical_frame'}
    assert (camera['qos']['reliability'], camera['qos']['durability']) == (
        'best_effort', 'volatile')


def test_parameters_and_logs_are_recorded_in_full_without_source_locations(target):
    tool = target.start_tool('run', '--manifest', 'manifest.yaml')
    tool.wait_until_it_says('Recording')
    extra = subprocess.Popen(
        ['docker', 'exec', '-i', target.name, '/ros_entrypoint.sh', 'python3', '-c', LOGGING_NODE],
        stdout=subprocess.PIPE, text=True)
    code, out, err = tool.finish()
    target.exec('pkill', '-f', 'create_node', check=True)
    printed, _ = extra.communicate(timeout=10)
    assert code == 0, err
    assert printed == 'READY\n'

    path, recording = target.latest('recordings/*.json')
    parameters = recording['parameters']
    assert set(parameters) == {*NODES, '/extra/logging'}
    assert all(parameters.values())
    assert parameters['/extra/logging']['label']['value'] == 'x' * 500
    assert parameters['/extra/logging']['gains']['value'] == [1.0, 2.5]

    log = recording['topics']['/rosout']
    logs = [entry for entry in log['logs'] if entry[0].startswith('extra.')]
    assert len(log['logs']) == len(log['messages'])
    # None of the entries that the node stored before the tool listened is lost.
    assert [text for _, _, text in logs if text.startswith('Starting')] == [
        f'Starting {i}' for i in range(390)]
    assert logs.count(['extra.logging', 30, 'Too hot']) >= 15
    assert logs.count(['extra.logging.driver', 40, 'No reply']) >= 3
    # Python nodes log the file `<string>` here, and the function `<lambda>` or `<module>`.
    assert not re.search(r'<string>|<lambda>|<module>|\.cpp|\.py"', path.read_text())


def seen_from_outside(target):
    """Return the rate of each topic, and all publishers, as another node sees them."""
    look = target.exec('python3', '-', '12', input=OBSERVER.read_text())
    assert look.returncode == 0, look.stderr
    seen = json.loads(look.stdout)
    # By the usual time between stamps, as the observer may miss messages or get them in a burst.
    stamps = {topic: [message['stamp'] for message in seen[key]] for topic, key in (
        ('/camera/image', 'images'), ('/detections', 'detections'), ('/grasp_pose', 'targets'),
        ('/joint_states', 'joint_states'))}
    return (
        {topic: 1e9 / median(b - a for a, b in zip(sent, sent[1:]))
         for topic, sent in stamps.items()},
        {(topic, publisher['node']) for topic, users in seen['topics'].items()
         for publisher in users['publishers'] if publisher['node'] != RECORDER})


def test_healthy_pipeline_behaves_the_same_while_it_is_recorded(target):
    rates_before, publishers_before = seen_from_outside(target)
    tool = target.start_tool('run', '--manifest', 'manifest.yaml', '--window', '25')
    tool.wait_until_it_says('Observing')
    rates_during, publishers_during = seen_from_outside(target)
    code, out, err = tool.finish()
    assert code == 0, err
    assert rates_before == HEALTHY_RATES
    assert rates_during == HEALTHY_RATES
    assert publishers_during == publishers_before
    assert out.startswith('No fault found.')


def test_healthy_pipeline_without_shared_ipc_could_not_be_checked(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml', share_ipc=False)
    assert code == 0, err
    assert out.startswith("Couldn't check the system: no messages received."), out
    assert '--ipc container:<name>' in out
    assert 'dead node' not in out
    _, report = target.latest('diagnoses/*/report.json')
    assert report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert {m['check'] for m in report['measurements'] if m['status'] != 'not_run'} == {
        'qos_compatible'}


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


def test_paused_camera_is_a_suspected_dead_node(target):
    # A process that is paused before the tool has discovered it never appears in the graph. That
    # is another fault, so then resume it and try again.
    for _ in range(3):
        # A process paused for 20 s leaves the graph, so the window must be shorter.
        tool = target.start_tool('run', '--manifest', 'manifest.yaml', '--window', '5')
        tool.wait_until_it_says('Recording')
        # Discovery takes at least 3 s from here, and the window starts 1 s later.
        time.sleep(2)
        target.exec('pkill', '-STOP', 'camera_driver', check=True)
        code, out, err = tool.finish()
        assert code == 0, err
        _, recording = target.latest('recordings/*.json')
        if '/camera_driver' in recording['nodes']:
            break
        target.exec('pkill', '-CONT', 'camera_driver', check=True)
    assert out.startswith('Diagnosed: /camera_driver is a dead node (suspected).'), out
    assert '/camera_driver does not answer parameter calls' in out

    assert recording['responding'] == {node: node != '/camera_driver' for node in NODES}
    assert [node for node in NODES if recording['parameters'][node] is None] == ['/camera_driver']
    _, report = target.latest('diagnoses/*/report.json')
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['label']) == (
        'dead_node', '/camera_driver', 'suspected')


@launched_with('camera_driver_args:=-p frame_rate:=10.0')
def test_slow_camera_is_a_slow_publisher_and_the_topics_after_it_are_symptoms(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    assert out.startswith('Diagnosed: /camera_driver is a slow publisher on /camera/image.')
    slow = pytest.approx(10, rel=0.03)
    assert rates(target) == {
        **HEALTHY_RATES, '/camera/image': slow, '/detections': slow, '/grasp_pose': slow}

    _, report = target.latest('diagnoses/*/report.json')
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['topic'], cause['label']) == (
        'slow_publisher', '/camera_driver', '/camera/image', 'confirmed')
    topics = {m['id']: m['topic'] for m in report['measurements']}
    assert [topics[i] for i in cause['should_recover']] == ['/detections', '/grasp_pose']
    dismissed = report['rules_answer']['dismissed_symptoms']
    assert [topics[d['measurement']] for d in dismissed] == ['/detections', '/grasp_pose']


@launched_with('robot_state_publisher_args:=-p publish_frequency:=0.2')
def test_slow_robot_state_publisher_has_stale_tf(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    names = ', '.join(sorted(MOVING_LINKS, key=lambda name: (name[6:10] != 'link', name)))
    assert out.startswith(f'Diagnosed: /robot_state_publisher has stale TF for {names}.'), out
    assert out.count('older than 0.5 s') == 1
    _, report = target.latest('diagnoses/*/report.json')
    causes = report['answer']['root_causes']
    assert {c['frame'] for c in causes} == MOVING_LINKS
    assert {(c['fault_type'], c['location'], c['label']) for c in causes} == {
        ('stale_tf', '/robot_state_publisher', 'confirmed')}
    for m in report['measurements']:
        if m['check'] == 'max_age' and m['frame'] in MOVING_LINKS:
            assert m['worst_age_s'] == pytest.approx(5, abs=0.2)


@launched_with('robot_state_publisher_args:=-p use_sim_time:=true')
def test_node_in_simulated_time_uses_the_clock_and_only_its_frames_are_not_checked(target):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    _, recording = target.latest('recordings/*.json')
    assert [(e['kind'], e['node']) for e in recording['endpoints'] if e['topic'] == '/clock'] == [
        ('subscriber', '/robot_state_publisher')]
    _, report = target.latest('diagnoses/*/report.json')
    ages = {m['frame']: m['status'] for m in report['measurements'] if m['check'] == 'max_age'}
    assert ages == {**dict.fromkeys(MOVING_LINKS, 'not_run'), 'object': 'passed'}, out
    assert '/robot_state_publisher uses /clock' in out


def test_static_frame_first_published_during_the_window_is_recorded(target):
    # With its only publisher gone, nobody listens to /tf_static when the window starts.
    target.exec('pkill', '-INT', 'robot_state_pub', check=True)
    time.sleep(3)
    tool = target.start_tool('run', '--manifest', 'manifest.yaml')
    time.sleep(10)
    late = subprocess.Popen(
        ['docker', 'exec', target.name, '/ros_entrypoint.sh', 'ros2', 'run', 'tf2_ros',
         'static_transform_publisher', '--frame-id', 'panda_link0', '--child-frame-id', 'late'])
    code, out, err = tool.finish()
    late.kill()
    assert code == 0, err

    _, recording = target.latest('recordings/*.json')
    appeared = [c['t_s'] for c in recording['changes'] if c['change'] == 'appeared'
                and c.get('endpoint', {}).get('topic') == '/tf_static'
                and c['endpoint']['kind'] == 'publisher']
    assert appeared and 0 < appeared[0] < recording['window_s']
    (held,) = recording['topics']['/tf_static']['transforms']
    assert [child for _, child, *_ in held] == ['late']


def test_rates_are_right_even_if_the_tool_misses_messages(target):
    tool = target.start_tool('run', '--manifest', 'manifest.yaml')
    time.sleep(10)
    # The recorder is now inside its window. Freeze it, so that its queues overflow.
    docker('pause', f'{target.name}-tool', check=True)
    time.sleep(5)
    docker('unpause', f'{target.name}-tool', check=True)
    code, out, err = tool.finish()
    assert code == 0, err

    _, report = target.latest('diagnoses/*/report.json')
    assert rates(target) == HEALTHY_RATES
    for rate in report['rates']:
        if rate['topic'] in HEALTHY_RATES:
            assert rate['corrected'] and rate['lost'] > 50, rate
    # What was missed may have kept the frames fresh, so their ages can't all be judged.
    assert out.startswith('No fault found, but checks incomplete.')


def assert_detector_is_blamed(target, fault_type, label, *quotes):
    code, out, err = target.run_tool('run', '--manifest', 'manifest.yaml')
    assert code == 0, err
    _, report = target.latest('diagnoses/*/report.json')
    assert report['answer']['outcome'] == 'diagnosed', out
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['topic'], cause['label']) == (
        fault_type, '/object_detector', '/camera/image', label)
    for quote in quotes:
        assert quote in out


@launched_with('object_detector_args:='
               '-p qos_overrides./camera/image.subscription.reliability:=reliable')
def test_detector_asking_for_reliable_images_is_a_qos_mismatch(target):
    assert_detector_is_blamed(
        target, 'qos_mismatch', 'confirmed',
        'Diagnosed: /object_detector has a QoS mismatch on /camera/image.',
        'manifest: topics./camera/image.reliability: best_effort')


@launched_with('object_detector_args:='
               '-p qos_overrides./camera/image.subscription.durability:=transient_local')
def test_detector_asking_for_stored_images_is_a_qos_mismatch(target):
    assert_detector_is_blamed(
        target, 'qos_mismatch', 'confirmed',
        'Diagnosed: /object_detector has a QoS mismatch on /camera/image.',
        'manifest: topics./camera/image.durability: volatile')


@launched_with('object_detector_args:=-r /camera/image:=/other/image')
def test_detector_on_a_wrong_topic_is_a_wrong_remap(target):
    assert_detector_is_blamed(
        target, 'wrong_remap', 'suspected',
        '/object_detector does not subscribe to /camera/image, but subscribes to /other/image')


def recorder_info(target):
    """Return what `ros2 node info` says about the recorder, once it shows its subscriptions."""
    deadline = time.monotonic() + 15
    while True:
        # Each look discovers the system anew, and may not find all of it in its 2 s. One that takes
        # too long is interrupted, not killed, so that its own node doesn't stay in the graph.
        try:
            look = target.exec('timeout', '-s', 'INT', '-k', '2', '10', 'ros2', 'node', 'info',
                               '--no-daemon', '--spin-time', '2', RECORDER, timeout=15)
        except subprocess.TimeoutExpired as error:
            pytest.fail(f'`ros2 node info` hung:\n{error.stderr}')
        seen = look.stdout
        if look.returncode == 0 and '/camera/image: ' in seen.split('Publishers:')[0]:
            return seen
        assert time.monotonic() < deadline, (
            f'the recorder did not become visible; `ros2 node info` exited with '
            f'{look.returncode}\nstdout:\n{seen}\nstderr:\n{look.stderr}')


def test_recorder_leaves_no_trace_and_hides_nobody_else(target):
    # Finding the recorder can take almost 30 s, and the extra nodes must still appear after that.
    tool = target.start_tool('run', '--manifest', 'manifest.yaml', '--window', '40')
    tool.wait_until_it_says('Observing')
    seen = recorder_info(target)
    extra = subprocess.Popen(
        ['docker', 'exec', '-i', target.name, '/ros_entrypoint.sh', 'python3', '-c', EXTRA_NODES])
    code, out, err = tool.finish()
    assert code == 0, err
    extra.kill()

    assert RECORDER in seen
    names = [line.split(':')[0].strip()
             for line in seen.split('Publishers:')[1].splitlines() if ': ' in line]
    assert all(name.startswith(RECORDER + '/') for name in names), seen
    assert 'srv' not in seen

    assert out.startswith('No fault found.')
    _, recording = target.latest('recordings/*.json')
    assert recording['nodes'] == sorted([*NODES, '/_hidden', '/extra'])
    assert RECORDER not in json.dumps(recording)
    # Nothing spins the hidden node, so it can't answer.
    assert recording['responding'] == {
        **dict.fromkeys(NODES, True), '/extra': True, '/_hidden': False}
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


def diagnose_without_a_manifest(target):
    code, out, err = target.run_tool('run')
    assert code == 0, err
    _, report = target.latest('diagnoses/*/report.json')
    assert report['manifest'] is None
    return out, report


def test_healthy_pipeline_without_a_manifest_has_no_fault(target):
    out, report = diagnose_without_a_manifest(target)
    assert out.startswith('No fault found.'), out
    assert '/camera/image is published at 30' in out or '/camera/image is published at 29' in out

    _, recording = target.latest('recordings/*.json')
    parameters = recording['parameters']
    assert set(parameters) == set(NODES)
    assert parameters['/camera_driver']['frame_rate']['value'] == 30.0
    assert parameters['/arm_controller']['publish_rate']['value'] == 50.0
    assert parameters['/object_detector']['use_sim_time']['value'] is False
    # The pipeline sets no deadline, so nothing but the parameters states a target.
    assert {m['topic'] for m in report['measurements'] if m['check'] == 'min_rate'} == {
        '/camera/image', '/joint_states'}


@launched_with('object_detector_args:='
               '-p qos_overrides./camera/image.subscription.reliability:=reliable')
def test_qos_mismatch_without_a_manifest_names_both_sides(target):
    out, report = diagnose_without_a_manifest(target)
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['topic'], cause['label']) == (
        'qos_mismatch', ['/camera_driver', '/object_detector'], '/camera/image', 'confirmed'), out


@launched_with('object_detector_args:=-r /camera/image:=/other/image')
def test_wrong_remap_without_a_manifest_is_suspected(target):
    out, report = diagnose_without_a_manifest(target)
    (cause,) = report['answer']['root_causes']
    assert (cause['fault_type'], cause['location'], cause['topic'], cause['label']) == (
        'wrong_remap', '/object_detector', '/camera/image', 'suspected'), out


def test_node_killed_during_the_window_is_seen_to_leave(target):
    tool = target.start_tool('run', '--window', '15')
    tool.wait_until_it_says('Observing')
    # Asked to stop, it says goodbye, so it leaves the graph at once.
    target.exec('pkill', '-INT', 'camera_driver', check=True)
    code, out, err = tool.finish()
    assert code == 0, err
    assert '/camera_driver left the ROS graph' in out
    _, report = target.latest('diagnoses/*/report.json')
    assert [(c['fault_type'], c['location'], c['label'])
            for c in report['answer']['root_causes']] == [
        ('dead_node', '/camera_driver', 'suspected')], out


def test_unshared_ipc_without_a_manifest_could_not_be_checked(target):
    code, out, err = target.run_tool('run', share_ipc=False)
    assert code == 0, err
    assert out.startswith("Couldn't check the system: no messages received."), out
    _, report = target.latest('diagnoses/*/report.json')
    assert report['answer']['outcome'] == 'no fault found, but checks incomplete'
