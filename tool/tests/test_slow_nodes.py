"""One slow node that fails several checks: one root cause, unless something tells them apart."""
import pytest

from conftest import causes, endpoint, heard, recording, transforms

# /camera -> /image -> /detector -> /found -> /planner -> /plan, and /detector -> /count and frames.
MANIFEST = """\
nodes: [/camera, /detector, /planner]
topics:
  /image: {publishers: [/camera], subscribers: [/detector], min_rate_hz: 25}
  /found: {publishers: [/detector], subscribers: [/planner], min_rate_hz: 20}
  /count: {publishers: [/detector], min_rate_hz: 20}
  /plan: {publishers: [/planner], min_rate_hz: 20}
frames:
  - {parent: camera, child: object, publisher: /detector, max_age_s: 0.5}
  - {parent: camera, child: table, publisher: /detector, max_age_s: 0.5}
"""
ENDPOINTS = [endpoint(kind, node, topic) for kind, node, topic in (
    ('publisher', '/camera', '/image'), ('subscriber', '/detector', '/image'),
    ('publisher', '/detector', '/found'), ('subscriber', '/planner', '/found'),
    ('publisher', '/detector', '/count'), ('publisher', '/planner', '/plan'),
    ('publisher', '/detector', '/tf'))]


def frames(hz, *children, **options):
    return transforms(hz, *(children or ('object', 'table')), **options)


def detector(image=30, found=30, count=30, plan=30, tf=None, **options):
    """The whole system, healthy by default, with the rate of each topic."""
    return recording(
        nodes=['/camera', '/detector', '/planner'], endpoints=ENDPOINTS,
        topics={'/image': heard(image), '/found': heard(found), '/count': heard(count),
                '/plan': heard(plan), '/tf': tf or frames(30)}, **options)


@pytest.fixture
def run(run):
    def run_detector(recording, manifest=MANIFEST):
        return run(recording, manifest)
    return run_detector


def evidence(result):
    """Return the topics and frames that each cause is based on."""
    found = {m['id']: m for m in result.report['measurements']}
    return [[found[i].get('frame') or found[i]['topic'] for i in cause['evidence']]
            for cause in result.report['answer']['root_causes']]


def test_slow_topic_and_stale_frame_of_one_node_are_one_slow_publisher(run):
    result = run(detector(found=1, tf=frames(1)))

    assert causes(result) == [('slow_publisher', '/detector', '/found', 'confirmed')]
    assert result.report['answer']['root_causes'][0]['frame'] is None
    assert evidence(result) == [['/found', 'object', 'table']]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert result.out.startswith("""\
Diagnosed: /detector is a slow publisher on /found with stale TF for object, table.
Blamed by: the rules
What to do: check first whether /detector is overloaded, then the rate that it is set to publish \
each of these at: /found, object, table.

Evidence
""")
    assert '/found is published at 1.00 Hz' in result.out
    assert 'object, table were older than 0.5 s' in result.out


def test_slow_topics_of_one_node_are_one_slow_publisher_without_a_topic(run):
    result = run(detector(found=1, count=2))

    assert causes(result) == [('slow_publisher', '/detector', None, 'confirmed')]
    assert evidence(result) == [['/found', '/count']]
    assert result.out.startswith(
        'Diagnosed: /detector is a slow publisher on /found and /count.\n')
    assert '/found is published at 1.00 Hz' in result.out
    assert '/count is published at 2.00 Hz' in result.out


def test_two_slow_topics_and_a_stale_frame_of_one_node_are_one_slow_publisher(run):
    result = run(detector(found=1, count=2, tf=frames(1)))

    assert causes(result) == [('slow_publisher', '/detector', None, 'confirmed')]
    assert result.out.startswith('Diagnosed: /detector is a slow publisher on /found and /count '
                                 'with stale TF for object, table.\n')


def test_what_is_downstream_of_one_merged_topic_is_still_a_symptom(run):
    result = run(detector(found=1, count=1, plan=1))

    assert causes(result) == [('slow_publisher', '/detector', None, 'confirmed')]
    assert evidence(result) == [['/found', '/count']]
    assert '/plan is published' in result.out.split('Should recover once this is fixed')[1]


def test_what_is_downstream_of_a_merged_frame_is_still_a_symptom(run):
    # Only the frames lead to /planner here.
    manifest = MANIFEST.replace(
        '  /plan:', '  /tf: {subscribers: [/planner]}\n  /plan:')
    listening = detector(count=1, plan=1, tf=frames(1))
    listening['endpoints'] = [
        *ENDPOINTS, endpoint('subscriber', '/planner', '/tf')]
    result = run(listening, manifest)

    assert causes(result) == [('slow_publisher', '/detector', '/count', 'confirmed')]
    assert evidence(result) == [['/count', 'object', 'table']]
    assert '/plan is published' in result.out.split('Should recover once this is fixed')[1]


def test_merged_cause_is_only_suspected_if_one_of_its_checks_is(run):
    # Unlike a slow topic, a frame doesn't show that a node which never answers has not hung.
    unanswered = {'/detector': False}
    topics = run(detector(found=1, count=1, responding=unanswered))
    both = run(detector(found=1, tf=frames(1), responding=unanswered))

    assert causes(topics) == [('slow_publisher', '/detector', None, 'confirmed')]
    assert causes(both) == [('slow_publisher', '/detector', '/found', 'suspected')]
    assert 'with stale TF for object, table (suspected).' in both.out


def test_merged_cause_is_only_suspected_if_a_fault_may_have_got_past_a_healthy_topic(run):
    # The slow /plan leads to /camera, whose /image keeps its rate but may say something wrong.
    fed_back = detector(count=1, plan=1, tf=frames(1))
    fed_back['endpoints'] = [*ENDPOINTS, endpoint('subscriber', '/camera', '/plan')]
    result = run(fed_back)

    assert ('slow_publisher', '/detector', '/count', 'suspected') in causes(result)
    assert ['/count', 'object', 'table'] in evidence(result)


def test_silent_topic_is_a_cause_beside_a_slow_node(run):
    result = run(detector(found=1, count=0, tf=frames(1)))

    assert causes(result) == [
        ('slow_publisher', '/detector', '/found', 'confirmed'),
        ('slow_publisher', '/detector', '/count', 'confirmed')]
    assert evidence(result) == [['/found', 'object', 'table'], ['/count']]


@pytest.mark.parametrize('tf', [
    frames(30, 'table'),                              # The object never arrives,
    frames(30, 'table', 'object', end_s=-0.5),        # or both came only before the window.
])
def test_frame_that_is_not_sent_is_a_cause_beside_a_slow_node(run, tf):
    result = run(detector(found=1, count=1, tf=tf))

    assert ('slow_publisher', '/detector', None, 'confirmed') in causes(result)
    assert ['/found', '/count'] in evidence(result) and ['object'] in evidence(result)


def test_frame_that_is_already_old_when_sent_is_a_cause_beside_a_slow_node(run):
    result = run(detector(found=1, count=1, tf=frames(30, stamp_age_s=2)))

    # Its doubtful label doesn't spread to the slow node.
    assert causes(result) == [
        ('slow_publisher', '/detector', None, 'confirmed'),
        ('stale_tf', '/detector', None, 'suspected'), ('stale_tf', '/detector', None, 'suspected')]
    assert evidence(result) == [['/found', '/count'], ['object'], ['table']]


def test_node_with_only_stale_frames_still_has_stale_tf(run):
    result = run(detector(tf=frames(1)))

    assert causes(result) == [('stale_tf', '/detector', None, 'confirmed')] * 2


def test_slow_topics_of_two_nodes_are_two_causes(run):
    # /plan doesn't depend on /count.
    result = run(detector(count=1, plan=1))

    assert [(cause[1], cause[2]) for cause in causes(result)] == [
        ('/detector', '/count'), ('/planner', '/plan')]


@pytest.mark.parametrize('topic', ['/tf', '/found', '/plan'])
def test_slow_node_that_its_own_output_leads_back_to_is_still_one_cause(run, topic):
    # A node that sends frames often listens to /tf as well. Nothing checks the rate of these
    # inputs, or they are too slow themselves, so the cause is only suspected.
    listening = detector(found=1, count=1, tf=frames(1))
    listening['endpoints'] = [*ENDPOINTS, endpoint('subscriber', '/detector', topic)]
    unchecked = '  /plan: {publishers: [/planner], min_rate_hz: 20}\n'
    result = run(listening, MANIFEST.replace(unchecked, ''))

    assert causes(result) == [('slow_publisher', '/detector', None, 'suspected')]
    assert evidence(result) == [['/found', '/count', 'object', 'table']]
    assert 'Should recover' not in result.out


def test_slow_tf_topic_is_merged_with_the_frames_on_it(run):
    manifest = MANIFEST.replace('  /plan:', '  /tf: {min_rate_hz: 20}\n  /plan:')
    result = run(detector(tf=frames(1)), manifest)

    assert causes(result) == [('slow_publisher', '/detector', '/tf', 'confirmed')]
    assert evidence(result) == [['/tf', 'object', 'table']]


def test_slow_node_in_a_loop_with_another_slow_node_is_unexplained(run):
    circle = detector(found=1, count=1, plan=1)
    circle['endpoints'] = [*ENDPOINTS, endpoint('subscriber', '/detector', '/plan')]
    result = run(circle)

    assert result.report['answer']['outcome'] == "I don't know"
