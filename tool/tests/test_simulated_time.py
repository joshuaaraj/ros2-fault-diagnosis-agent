"""Which frames' ages can be judged while something uses /clock."""
import pytest

from conftest import endpoint, heard, recording, together, transforms

# /camera -> /image -> /detector -> object, and /arm -> link, which has nothing to do with it.
MANIFEST = """\
nodes: [/camera, /detector, /arm]
topics:
  /image: {publishers: [/camera], subscribers: [/detector], min_rate_hz: 25}
  /tf: {publishers: [/detector, /arm]}
frames:
  - {child: object, publisher: /detector, max_age_s: 0.5}
  - {child: link, publisher: /arm, max_age_s: 0.5}
"""
IMAGE = endpoint('publisher', '/camera', '/image')
ENDPOINTS = [IMAGE, endpoint('subscriber', '/detector', '/image'),
             endpoint('publisher', '/detector', '/tf'), endpoint('publisher', '/arm', '/tf')]
DAY_S = 24 * 60 * 60


def clock(node, kind='subscriber'):
    return endpoint(kind, node, '/clock', type='rosgraph_msgs/msg/Clock')


def robot(*clocks, object_age_s=0.0, link_age_s=0.0, endpoints=ENDPOINTS, tf=None, **options):
    """A system whose frames are sent often enough, with stamps of the given ages."""
    return recording(
        nodes=['/arm', '/camera', '/detector', '/simulator'],
        endpoints=[*endpoints, *clocks],
        topics={'/image': heard(30), '/tf': tf or together(
            transforms(50, 'object', stamp_age_s=object_age_s),
            transforms(50, 'link', first=5000, stamp_age_s=link_age_s))}, **options)


@pytest.fixture
def run(run):
    def run_robot(recording, manifest=MANIFEST):
        return run(recording, manifest)
    return run_robot


def ages(result):
    """Return the status of each frame's age, and why it wasn't checked, if so."""
    return {m['frame']: (m['status'], m['problem'])
            for m in result.report['measurements'] if m['check'] == 'max_age'}


PASSED, FAILED = ('passed', None), ('failed', None)


@pytest.mark.parametrize('kind', ['publisher', 'subscriber'])
def test_stale_frame_is_diagnosed_if_only_an_unrelated_node_uses_the_clock(run, kind):
    result = run(robot(clock('/simulator', kind), link_age_s=3))

    assert ages(result) == {'object': PASSED, 'link': FAILED}
    assert [(c['fault_type'], c['location'], c['frame'])
            for c in result.report['answer']['root_causes']] == [('stale_tf', '/arm', 'link')]


def test_frame_is_not_checked_if_its_publisher_uses_the_clock_but_others_are(run):
    result = run(robot(clock('/detector'), object_age_s=3, link_age_s=3))

    assert ages(result) == {
        'object': ('not_run', '/detector uses /clock, so the age of a stamp is unknown'),
        'link': FAILED}
    assert 'object: /detector uses /clock, so the age of a stamp is unknown' in result.out


@pytest.mark.parametrize('kind', ['publisher', 'subscriber'])
def test_frame_is_not_checked_if_a_node_upstream_uses_the_clock(run, kind):
    result = run(robot(clock('/camera', kind), object_age_s=3, link_age_s=3))

    assert ages(result) == {
        'object': ('not_run', '/detector depends on /camera, which uses /clock, so the age of a '
                              'stamp is unknown'),
        'link': FAILED}


def test_node_downstream_of_a_frame_says_nothing_about_its_time(run):
    listener = endpoint('subscriber', '/simulator', '/tf')
    result = run(robot(listener, clock('/simulator'), object_age_s=3))

    assert ages(result) == {'object': FAILED, 'link': PASSED}


# Behind the real time, as if the simulated time started at 0, or ahead of it.
@pytest.mark.parametrize('age_s, expected', [
    (DAY_S - 60, 'failed'), (DAY_S + 60, 'not_run'), (-DAY_S - 60, 'not_run'),
    (60 - DAY_S, 'passed')])
def test_frame_with_stamps_far_from_real_time_is_not_checked(run, age_s, expected):
    # Such as one that a bridge sends for the simulator.
    result = run(robot(clock('/simulator', 'publisher'), link_age_s=age_s))

    status, problem = ages(result)['link']
    assert status == expected and ages(result)['object'] == PASSED
    if expected == 'not_run':
        assert problem == ('the stamps are more than a day from when they were sent, and something '
                           'uses /clock, so the age of a stamp is unknown')


UNKNOWN = ('something uses /clock, and it may be the unknown publisher of the frame, so the age of '
           'a stamp is unknown')


def test_frame_whose_publisher_is_unknown_is_not_checked(run):
    manifest = MANIFEST.replace('child: link, publisher: /arm', 'child: link')
    result = run(robot(clock('/simulator'), link_age_s=3), manifest)

    assert ages(result) == {'object': PASSED, 'link': ('not_run', UNKNOWN)}


def test_only_publisher_is_known_without_the_manifest(run):
    manifest = 'frames: [{child: link, max_age_s: 0.5}]'
    only = {'endpoints': [endpoint('publisher', '/arm', '/tf')],
            'tf': transforms(50, 'link', stamp_age_s=3)}

    assert ages(run(robot(clock('/simulator'), **only), manifest)) == {'link': FAILED}
    assert ages(run(robot(clock('/arm'), **only), manifest))['link'][0] == 'not_run'


def test_frame_that_another_node_must_have_sent_has_an_unknown_publisher(run):
    # It arrives, but /arm has no publisher on /tf.
    others = [e for e in ENDPOINTS if e['node'] != '/arm']
    result = run(robot(clock('/simulator'), endpoints=others, link_age_s=3))

    assert ages(result)['link'] == ('not_run', UNKNOWN)


def test_frame_that_never_arrives_is_a_violation_even_if_its_publisher_uses_the_clock(run):
    result = run(robot(clock('/arm'), tf=transforms(50, 'object')))

    assert ages(result) == {'object': PASSED, 'link': FAILED}


@pytest.mark.parametrize('change', ['appeared', 'disappeared'])
def test_clock_endpoint_that_was_there_for_a_part_of_the_window_counts(run, change):
    event = {'t_s': 5.0, 'change': change, 'endpoint': clock('/arm')}
    result = run(robot(changes=[event], link_age_s=3))

    assert ages(result)['object'] == PASSED and ages(result)['link'][0] == 'not_run'


def test_node_upstream_that_vanished_during_the_window_counts(run):
    # Only the graph shows that it feeds /camera, and no longer at the end of the window.
    raw = endpoint('subscriber', '/camera', '/raw')
    gone = [{'t_s': 10.0, 'change': 'disappeared', 'endpoint': e}
            for e in (clock('/simulator'), endpoint('publisher', '/simulator', '/raw'))]
    result = run(robot(raw, changes=gone, object_age_s=3, link_age_s=3))

    assert ages(result)['object'][0] == 'not_run' and ages(result)['link'] == FAILED


def test_one_stamp_far_from_real_time_does_not_hide_a_stale_frame(run):
    # Such as one that was not filled in.
    link = transforms(50, 'link', stamp_age_s=3)
    link['transforms'][0][0][2] = 0
    tf = together(transforms(50, 'object', first=5000), link)
    result = run(robot(clock('/simulator'), tf=tf))

    assert ages(result) == {'object': PASSED, 'link': FAILED}


def test_clock_endpoint_of_an_undiscovered_node_counts_for_every_frame(run):
    result = run(robot(clock(None), link_age_s=3))

    assert set(ages(result).values()) == {
        ('not_run', 'an undiscovered node uses /clock, so the age of a stamp is unknown')}


def test_clock_endpoint_whose_node_was_discovered_later_belongs_to_that_node(run):
    known = clock('/simulator')
    named_late = [{'t_s': 5.0, 'change': 'disappeared', 'endpoint': dict(known, node=None)},
                  {'t_s': 5.0, 'change': 'appeared', 'endpoint': known}]
    result = run(robot(known, changes=named_late, link_age_s=3))

    assert ages(result) == {'object': PASSED, 'link': FAILED}


def test_without_a_clock_stamps_far_from_real_time_are_too_old(run):
    assert ages(run(robot(link_age_s=2 * DAY_S))) == {'object': PASSED, 'link': FAILED}
