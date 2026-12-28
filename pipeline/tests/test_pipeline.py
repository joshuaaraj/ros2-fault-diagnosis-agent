"""The pipeline runs in Docker and is observed from outside with ROS tools."""
from pathlib import Path

import pytest
import yaml

MANIFEST = yaml.safe_load(Path(__file__).parents[1].joinpath('manifest.yaml').read_text())


@pytest.fixture(scope='module')
def healthy(launch):
    return launch()


@pytest.fixture(scope='module')
def seen(healthy):
    # Long enough to see the square jump at least once.
    return healthy.observe(8)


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


def test_every_image_gives_one_detection_with_its_timestamp(seen):
    assert seen['rates']['/detections'] == pytest.approx(30, abs=2)
    stamps = [detection['stamp'] for detection in seen['detections']]
    assert len(set(stamps)) == len(stamps)
    # The windows of the two subscriptions can differ by a few messages at each end.
    images = {image['stamp'] for image in seen['images']}
    assert len(set(stamps) & images) >= 0.95 * len(images)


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
        assert (transform['parent'], transform['child']) == ('camera_optical_frame', 'object')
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


def test_healthy_pipeline_matches_its_manifest(healthy, seen):
    assert healthy.nodes() == sorted(MANIFEST['nodes'])
    for name, expected in MANIFEST['topics'].items():
        live = seen['topics'][name]
        for side in ('publishers', 'subscribers'):
            if side in expected:
                assert sorted(e['node'] for e in live[side]) == sorted(expected[side])
            for endpoint in live[side]:
                for field in ('type', 'reliability', 'durability'):
                    assert endpoint[field] == expected[field], (name, endpoint)
        assert seen['rates'][name] >= expected['min_rate_hz']
    for frame in MANIFEST['frames']:
        ages = [t['age_s'] for t in seen['transforms']
                if (t['parent'], t['child']) == (frame['parent'], frame['child'])]
        assert ages and max(ages) <= frame['max_age_s']
        assert [e['node'] for e in seen['topics']['/tf']['publishers']] == [frame['publisher']]


def test_healthy_pipeline_logs_no_warnings(healthy, seen):
    assert 'WARN' not in healthy.logs() and 'ERROR' not in healthy.logs()


def test_launch_option_changes_the_frame_rate(launch):
    pipeline = launch('camera_driver_args:=-p frame_rate:=15.0')
    assert '15.0' in pipeline.ros('ros2', 'param', 'get', '/camera_driver', 'frame_rate')
    assert pipeline.observe(5)['rates']['/camera/image'] == pytest.approx(15, abs=1.5)


def test_launch_option_remaps_a_topic(launch):
    pipeline = launch('object_detector_args:=-r /camera/image:=/other/image')
    detector = pipeline.ros('ros2', 'node', 'info', '--no-daemon', '/object_detector')
    assert '/other/image: sensor_msgs/msg/Image' in detector
    assert '/camera/image' not in detector


def test_launch_option_overrides_a_subscribers_reliability_and_durability(launch):
    override = '-p qos_overrides./camera/image.subscription.{}:={}'
    pipeline = launch('object_detector_args:=' + ' '.join([
        override.format('reliability', 'reliable'),
        override.format('durability', 'transient_local')]))
    publisher, subscriber = pipeline.endpoints('/camera/image').split('Subscription count')
    assert 'Reliability: BEST_EFFORT' in publisher and 'Durability: VOLATILE' in publisher
    assert 'Reliability: RELIABLE' in subscriber
    assert 'Durability: TRANSIENT_LOCAL' in subscriber

    assert pipeline.observe(6)['rates']['/detections'] == 0
    assert 'No image received for' in pipeline.logs()
