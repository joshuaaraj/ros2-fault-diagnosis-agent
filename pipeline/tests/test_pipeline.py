"""The pipeline runs in Docker and is observed from outside with ROS tools."""
import math
import time

import pytest

from conftest import MANIFEST


@pytest.fixture(scope='module')
def healthy(launch):
    return launch()


@pytest.fixture(scope='module')
def seen(healthy):
    # Long enough to see at least two cycles complete.
    return healthy.observe(25)


def test_camera_publishes_a_colour_image_at_about_30_hz(seen):
    assert seen['rates']['/camera/image'] == pytest.approx(30, abs=2)
    for image in seen['images']:
        assert image['size'] == [320, 240]
        assert image['encoding'] == 'rgb8'
        assert image['frame'] == 'camera_optical_frame'


def test_square_is_always_in_view_and_jumps(seen):
    boxes = [image['box'] for image in seen['images']]
    assert all(boxes)
    assert len({tuple(box) for box in boxes}) >= 2


# The observer's subscriptions have connected up to 1.5 s apart. The rest is headroom.
LONGEST_CONNECTION_GAP_NS = 5 * 10**9


def check_every_image_was_detected(seen):
    """Compare images with detections from when the observer was receiving both."""
    stamps = [detection['stamp'] for detection in seen['detections']]
    assert len(set(stamps)) == len(stamps)
    images = {image['stamp'] for image in seen['images']}
    assert images and stamps
    # A longer gap is not a late connection but a detector that was not publishing.
    assert min(stamps) - min(images) <= LONGEST_CONNECTION_GAP_NS
    # The detector may drop a few images, and the last ones may still be on their way.
    compared = {stamp for stamp in images if stamp >= min(stamps)}
    assert len(set(stamps) & compared) >= 0.95 * len(compared)


def test_every_image_gives_one_detection_with_its_timestamp(seen):
    assert seen['rates']['/detections'] == pytest.approx(30, abs=2)
    check_every_image_was_detected(seen)


def observation(detected):
    """What 25 s at 30 Hz looks like if only the images at these indices gave a detection."""
    images = [{'stamp': 10**18 + i * 33_333_333} for i in range(750)]
    return {'images': images, 'detections': [images[i] for i in detected]}


def test_detections_that_connect_a_few_seconds_late_are_not_missing():
    check_every_image_was_detected(observation(range(90, 750)))


@pytest.mark.parametrize('detected', [
    pytest.param([*range(90, 300), *range(350, 750)], id='gap in the middle'),
    pytest.param(range(700), id='stops early'),
    pytest.param(range(300, 750), id='starts 10 s late'),
    pytest.param([], id='never publishes'),
])
def test_missing_detections_fail_the_check(detected):
    with pytest.raises(AssertionError):
        check_every_image_was_detected(observation(detected))


def square_centres(seen):
    return {
        image['stamp']: ((image['box'][0] + image['box'][2]) / 2,
                         (image['box'][1] + image['box'][3]) / 2)
        for image in seen['images']}


def test_detection_is_centred_on_the_square(seen):
    centres = square_centres(seen)
    checked = 0
    for detection in seen['detections']:
        if detection['stamp'] in centres:
            assert detection['frame'] == 'camera_optical_frame'
            assert detection['centers'] == [pytest.approx(centres[detection['stamp']], abs=0.5)]
            checked += 1
    assert checked > 200


# Where the camera puts the square, in metres in its optical frame.
TABLE_POSITIONS = [(-0.20, -0.10), (0.15, 0.05), (-0.05, 0.12), (0.22, -0.08), (0.00, 0.00)]


def test_object_frame_follows_the_square_with_the_images_timestamp(seen):
    centres = square_centres(seen)
    pairs = set()
    checked = 0
    for transform in seen['transforms']:
        if transform['child'] != 'object':
            continue
        assert transform['parent'] == 'camera_optical_frame'
        if transform['stamp'] not in centres:
            continue
        x, y, z = transform['xyz']
        nearest = min(TABLE_POSITIONS, key=lambda p: abs(p[0] - x) + abs(p[1] - y))
        # One pixel covers 3.6 mm of the table.
        assert (x, y, z) == pytest.approx((nearest[0], nearest[1], 1.0), abs=0.004)
        pairs.add((centres[transform['stamp']], nearest))
        checked += 1
    assert checked > 200
    # Each place in the image maps to its own place on the table.
    assert len(pairs) == len({c for c, _ in pairs}) == len({p for _, p in pairs}) >= 2


def in_base_frame(camera_position):
    """Where a table position is from the arm's base, given the camera's fixed mounting."""
    x, y = camera_position
    return 0.5 - y, -x, 0.0


TARGETS = [in_base_frame(position) for position in TABLE_POSITIONS]


def test_planner_targets_the_object_in_the_arms_base_frame(seen):
    assert seen['rates']['/grasp_pose'] == pytest.approx(30, abs=2)
    aimed_at = set()
    for target in seen['targets']:
        assert target['frame'] == 'panda_link0'
        nearest = min(TARGETS, key=lambda p: math.dist(p, target['xyz']))
        assert target['xyz'] == pytest.approx(nearest, abs=0.004)
        aimed_at.add(nearest)
    assert len(aimed_at) >= 2


def test_arm_turns_its_base_towards_the_latest_target(seen):
    bearings = {target['stamp']: math.atan2(target['xyz'][1], target['xyz'][0])
                for target in seen['targets']}
    # The larger this joint's angle, the lower the hand.
    lowered = max(state['positions']['panda_joint2'] for state in seen['joint_states'])
    checked = set()
    for state in seen['joint_states']:
        if state['positions']['panda_joint2'] < lowered - 1e-6:
            continue
        # The arm last took a target when it began to descend, 1.25 to 1.75 s ago.
        if state['stamp'] - min(bearings) < 2e9:
            continue
        taken = [bearing for stamp, bearing in bearings.items()
                 if 1e9 <= state['stamp'] - stamp <= 2e9]
        base = state['positions']['panda_joint1']
        assert min(abs(base - bearing) for bearing in taken) < 0.01
        checked.add(round(base, 2))
    assert len(checked) >= 2


def oldest_age(seen, frame):
    """The greatest age that the newest transform of a frame reached while we watched."""
    stamps = [(t['received'], t['stamp'] / 1e9) for t in seen['transforms']
              if (t['parent'], t['child']) == (frame['parent'], frame['child'])]
    assert stamps, f'{frame} was not published'
    replaced = [received for received, _ in stamps[1:]] + [seen['ended']]
    return max(until - stamp for until, (_, stamp) in zip(replaced, stamps))


def test_healthy_pipeline_matches_its_manifest(healthy, seen):
    assert healthy.nodes() == sorted(MANIFEST['nodes'])
    for name, expected in MANIFEST['topics'].items():
        live = seen['topics'][name]
        for side in ('publishers', 'subscribers'):
            if side in expected:
                assert sorted(e['node'] for e in live[side]) == sorted(expected[side]), name
            for endpoint in live[side]:
                assert endpoint['type'] == expected['type'], (name, endpoint)
                assert endpoint['durability'] == expected['durability'], (name, endpoint)
        for endpoint in live['publishers']:
            assert endpoint['reliability'] == expected['reliability'], (name, endpoint)
        if 'min_rate_hz' in expected:
            assert seen['rates'][name] >= expected['min_rate_hz'], name
    static = [frame for frame in MANIFEST['frames'] if frame.get('static')]
    assert sorted(seen['static_frames']) == sorted([f['parent'], f['child']] for f in static)
    moving = [frame for frame in MANIFEST['frames'] if not frame.get('static')]
    assert {(t['parent'], t['child']) for t in seen['transforms']} == {
        (f['parent'], f['child']) for f in moving}
    for frame in moving:
        assert oldest_age(seen, frame) <= frame['max_age_s'], frame


def test_subscribers_ask_for_the_intended_reliability(seen):
    reliability = {name: [e['reliability'] for e in seen['topics'][name]['subscribers']]
                   for name in MANIFEST['topics']}
    assert reliability == {
        '/camera/image': ['best_effort'],
        '/detections': ['reliable'],
        '/grasp_pose': ['reliable'],
        '/joint_states': ['best_effort'],
        '/cycle_count': [],
        '/tf': ['reliable'],
    }


def test_cycle_count_keeps_rising(seen):
    counts = seen['cycle_counts']
    assert len(counts) >= 2
    assert counts == list(range(counts[0], counts[0] + len(counts)))
    times = seen['cycle_times']
    assert (times[-1] - times[0]) / (len(times) - 1) == pytest.approx(10, abs=1)


def test_healthy_pipeline_logs_no_warnings(healthy, seen):
    assert 'WARN' not in healthy.logs() and 'ERROR' not in healthy.logs()


def test_launch_option_changes_the_frame_rate(launch):
    pipeline = launch('camera_driver_args:=-p frame_rate:=15.0')
    assert '15.0' in pipeline.ros(
        'ros2', 'param', 'get', '--no-daemon', '--spin-time', '2', '/camera_driver', 'frame_rate')
    assert pipeline.observe(5)['rates']['/camera/image'] == pytest.approx(15, abs=1.5)


def test_launch_option_remaps_a_topic(launch):
    pipeline = launch('object_detector_args:=-r /camera/image:=/other/image')
    detector = pipeline.ros(
        'ros2', 'node', 'info', '--no-daemon', '--spin-time', '2', '/object_detector')
    assert '/other/image: sensor_msgs/msg/Image' in detector
    assert '/camera/image' not in detector


def test_launch_option_overrides_a_subscribers_reliability_and_durability(launch):
    override = '-p qos_overrides./camera/image.subscription.{}:={}'
    pipeline = launch('object_detector_args:=' + ' '.join([
        override.format('reliability', 'reliable'),
        override.format('durability', 'transient_local')]))
    publisher, subscriber = pipeline.topic_info('/camera/image').split('Subscription count')
    assert 'Reliability: BEST_EFFORT' in publisher and 'Durability: VOLATILE' in publisher
    assert 'Reliability: RELIABLE' in subscriber
    assert 'Durability: TRANSIENT_LOCAL' in subscriber

    assert pipeline.observe(6)['rates']['/detections'] == 0
    assert 'No image received for' in pipeline.logs()


def test_launch_option_changes_the_joint_state_rate(launch):
    pipeline = launch('arm_controller_args:=-p publish_rate:=20.0')
    assert pipeline.observe(5)['rates']['/joint_states'] == pytest.approx(20, abs=2)


def test_killing_the_camera_stops_the_cycles_but_not_the_arm(launch):
    pipeline = launch()
    before = pipeline.observe(12)
    assert before['cycle_counts']
    pipeline.ros('pkill', '-9', 'camera_driver')
    # One cycle takes about 10 s, and the arm finishes the one it is in.
    time.sleep(13)

    after = pipeline.observe(12)
    assert after['cycle_counts'] == []
    assert after['targets'] == []
    assert after['rates']['/joint_states'] >= 40
    for frame in MANIFEST['frames']:
        if frame['child'].startswith('panda_') and not frame.get('static'):
            assert oldest_age(after, frame) <= frame['max_age_s'], frame
    held = [state['positions'] for state in after['joint_states']]
    assert all(positions == held[0] for positions in held)
    assert held[0]['panda_joint1'] == 0.0


def test_planner_publishes_nothing_while_the_arms_transforms_are_stale(launch):
    pipeline = launch()
    assert pipeline.observe(4)['targets']
    pipeline.ros('pkill', '-9', 'arm_controller')
    time.sleep(1)

    after = pipeline.observe(5)
    assert after['rates']['/detections'] >= 20
    assert after['targets'] == []
