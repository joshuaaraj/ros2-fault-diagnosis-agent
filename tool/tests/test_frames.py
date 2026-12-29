"""Frames: too old, missing, and what made them so."""
import pytest

from conftest import causes, endpoint, heard, recording, together, transforms

# /camera -> /image -> /detector -> object -> /planner -> /grasp -> /arm -> /joints -> /state
# -> the links -> /planner. So the whole system is a circle that the camera feeds into.
MANIFEST = """\
nodes: [/camera, /detector, /planner, /arm, /state]
topics:
  /image: {publishers: [/camera], subscribers: [/detector], min_rate_hz: 25}
  /grasp: {publishers: [/planner], subscribers: [/arm], min_rate_hz: 20}
  /joints: {publishers: [/arm], subscribers: [/state], min_rate_hz: 40}
  /tf: {publishers: [/detector, /state], subscribers: [/planner]}
frames:
  - {parent: world, child: camera, publisher: /state, static: true}
  - {parent: camera, child: object, publisher: /detector, max_age_s: 0.5}
  - {parent: world, child: link1, publisher: /state, max_age_s: 0.5}
  - {parent: link1, child: link2, publisher: /state, max_age_s: 0.5}
"""
NODES = ['/arm', '/camera', '/detector', '/planner', '/state']
ENDPOINTS = [endpoint(kind, node, topic) for kind, node, topic in (
    ('publisher', '/camera', '/image'), ('subscriber', '/detector', '/image'),
    ('publisher', '/planner', '/grasp'), ('subscriber', '/arm', '/grasp'),
    ('publisher', '/arm', '/joints'), ('subscriber', '/state', '/joints'),
    ('publisher', '/detector', '/tf'), ('publisher', '/state', '/tf'),
    ('subscriber', '/planner', '/tf'))]
ENDPOINTS.append(
    endpoint('publisher', '/state', '/tf_static', durability='transient_local'))


def links(hz=50, *children, **options):
    return transforms(hz, *(children or ('link1', 'link2')), **options)


def found(hz=30, **options):
    return transforms(hz, 'object', first=5000, **options)


STORED = transforms(1, 'camera', start_s=-1, end_s=0)


def robot(image=30, grasp=30, joints=50, tf=(links(), found()), static=STORED,
          without=None, endpoints=ENDPOINTS, **options):
    return recording(
        nodes=[n for n in NODES if n != without],
        endpoints=[e for e in endpoints if e['node'] != without],
        topics={'/image': heard(image), '/grasp': heard(grasp), '/joints': heard(joints),
                '/tf': together(*tf), '/tf_static': static}, **options)


@pytest.fixture
def run(run):
    def run_robot(recording, manifest=MANIFEST):
        return run(recording, manifest)
    return run_robot


def frame_causes(result):
    return [(c['fault_type'], c['location'], c['frame'], c['label'])
            for c in result.report['answer']['root_causes']]


def check(result, frame):
    (found,) = [m for m in result.report['measurements']
                if m.get('frame') == frame and m['check'] != 'frame_parent']
    return found


def failed(result):
    return {m.get('frame') or m['topic'] or m['node']
            for m in result.report['measurements'] if m['status'] == 'failed'}


def test_fresh_frames_are_no_fault(run):
    result = run(robot())

    assert result.report['answer']['outcome'] == 'no fault found'
    assert check(result, 'link1')['over_limit_share'] == 0
    assert result.out.endswith('Checks: 0 failed, 25 passed\n')


def test_frames_sent_too_rarely_are_stale_tf_at_their_publisher(run):
    # Sent at 1.5, 6.5 and 11.5 s, so each is too old for 4.5 s, 4.5 s and 3 s, and the frame
    # for at least 1 s before the first.
    result = run(robot(grasp=5, tf=(links(0.2, end_s=15), found())))

    assert frame_causes(result) == [
        ('stale_tf', '/state', 'link1', 'confirmed'), ('stale_tf', '/state', 'link2', 'confirmed')]
    link = check(result, 'link1')
    assert link['worst_age_s'] == pytest.approx(5, abs=0.01)
    assert link['over_limit_share'] == pytest.approx(13 / 15, abs=0.001)
    # /grasp is slow because of them.
    assert failed(result) == {'link1', 'link2', '/grasp'}
    assert result.report['answer']['outcome'] == 'diagnosed'


def test_frames_of_one_publisher_share_a_line_but_the_json_keeps_each(run):
    result = run(robot(tf=(links(0.2, end_s=15), found())))

    assert result.out == """\
Diagnosed: /state has stale TF for link1, link2.
Blamed by: the rules
What to do: check how often /state is set to publish its transforms, and whether it is overloaded.

Evidence
  M20, M21 (confirmed): link1, link2 were older than 0.5 s for at least 87% of the window, and \
5.00 s old at worst
     measured: 5.00 s old at worst, too old for at least 87% of the window, expected: at most \
0.5 s old for 90% of the window
     manifest: frames: link1, link2 (max_age_s: 0.5)

Checks: 2 failed, 23 passed
"""
    assert [c['evidence'] for c in result.report['answer']['root_causes']] == [['M20'], ['M21']]


def test_frames_of_one_publisher_that_fail_in_different_ways_do_not_share_a_line(run):
    result = run(robot(tf=(links(0.2, 'link1'), found())))

    assert 'link1 was older than 0.5 s' in result.out
    assert 'link2 never arrived' in result.out
    assert result.out.startswith('Diagnosed: /state has stale TF for link1, link2.')


def test_frames_sent_one_by_one_still_share_a_line(run):
    # Their numbers differ a little.
    one_by_one = links(0.2, 'link1', end_s=15), links(0.2, 'link2', start_s=-2, end_s=15)
    result = run(robot(tf=(*one_by_one, found())))

    assert 'link1, link2 were older than 0.5 s for at least 8' in result.out


@pytest.mark.parametrize('length_s, outcome', [(1.9, 'no fault found'), (2.1, 'diagnosed')])
def test_only_a_frame_too_old_for_a_tenth_of_the_window_is_a_fault(run, length_s, outcome):
    # The frame is fresh for the first 0.5 s without messages. The publisher itself stops, so
    # its numbers skip nothing.
    halted = found(100, end_s=5)
    resumed = transforms(100, 'object', start_s=5 + length_s,
                         first=halted['messages'][-1][2] + 1)
    result = run(robot(tf=(links(), halted, resumed)))

    assert result.report['answer']['outcome'] == outcome
    assert check(result, 'object')['worst_age_s'] == pytest.approx(length_s, abs=0.02)


def test_frame_whose_stamps_are_old_is_stale_however_often_it_is_sent(run):
    result = run(robot(tf=(links(), found(stamp_age_s=2))))

    # The stamps may come from the images, so this can't be proven to start at /detector.
    assert frame_causes(result) == [('stale_tf', '/detector', 'object', 'suspected')]
    assert check(result, 'object')['worst_age_s'] == pytest.approx(2.03, abs=0.01)
    assert 'object was older than 0.5 s for 100% of the window' in result.out
    assert 'check which time /detector stamps its transforms with' in result.out


def test_clocks_of_two_machines_do_not_make_a_frame_stale(run):
    result = run(robot(tf=(links(clock_error_s=-3600), found(clock_error_s=50))))

    assert result.report['answer']['outcome'] == 'no fault found'


def test_node_that_keeps_sending_frames_but_never_answers_is_only_suspected_of_stale_tf(run):
    # Unlike a slow publisher, which is confirmed if it kept publishing to the end.
    result = run(robot(tf=(links(1), found()), responding={'/state': False}))

    assert frame_causes(result) == [
        ('stale_tf', '/state', 'link1', 'suspected'), ('stale_tf', '/state', 'link2', 'suspected')]


def test_moving_frame_that_never_arrives_is_stale_tf(run):
    result = run(robot(tf=(links(50, 'link1'), found())))

    assert frame_causes(result) == [('stale_tf', '/state', 'link2', 'confirmed')]
    assert 'link2 never arrived' in result.out
    assert 'measured: never arrived, expected: at most 0.5 s old' in result.out


def test_missing_static_frame_is_unexplained_while_its_publisher_runs(run):
    result = run(robot(static=transforms(0)))

    assert result.report['answer']['outcome'] == "I don't know"
    assert failed(result) == {'camera'}
    assert '     why: /state is running, and no known fault makes it leave out a static frame' \
        in result.out


def test_static_frame_has_no_maximum_age(run):
    old = transforms(1, 'camera', stamp_age_s=10**6, start_s=-1, end_s=0)
    result = run(robot(static=old))

    assert result.report['answer']['outcome'] == 'no fault found'


def test_static_frame_that_its_publisher_does_not_store_may_have_been_missed(run):
    fleeting = [dict(e, qos={'reliability': 'reliable', 'durability': 'volatile'})
                for e in ENDPOINTS]
    result = run(robot(static=transforms(0), endpoints=fleeting))

    assert check(result, 'camera')['status'] == 'not_run'
    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'


def test_leading_slash_of_a_frame_does_not_matter(run):
    slashed = links(50, '/link1'), links(50, '/link2', parent='/link1')
    result = run(robot(tf=(*slashed, found(parent='/camera'))))

    assert result.report['answer']['outcome'] == 'no fault found'


def test_transforms_that_the_tool_missed_do_not_make_a_frame_stale(run):
    # The object's messages are all there, so the loss belongs to the links alone.
    lossy = links(lost=lambda t: 3 < t < 9)
    result = run(robot(tf=(lossy, found())))

    assert check(result, 'object')['missed'] == 0
    assert check(result, 'link1')['missed'] == 300
    assert check(result, 'link1')['status'] == 'not_run'
    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert ('M20, M21: link1, link2: this tool may have missed too many transforms to judge '
            'the age') in result.out


def test_one_missed_transform_can_not_hide_a_long_wait(run):
    # Sent every 5 s. One is missed, and could have kept the frame fresh for only 0.5 s.
    result = run(robot(tf=(links(0.2, end_s=15, lost=lambda t: 5 < t < 9), found())))

    assert check(result, 'link1')['missed'] == 1
    assert frame_causes(result)[0] == ('stale_tf', '/state', 'link1', 'confirmed')


def test_other_messages_of_the_same_publisher_are_not_missed_ones(run):
    # One node sends link1 at 50 Hz and link2 at 0.2 Hz, each in messages of its own.
    fast = links(50, 'link1')
    slow = transforms(0.2, 'link2', end_s=15)
    everything = together(fast, slow)
    for number, message in enumerate(everything['messages']):
        message[2] = number
    result = run(robot(tf=(everything, found())))

    assert frame_causes(result) == [('stale_tf', '/state', 'link2', 'confirmed')]
    assert check(result, 'link2')['missed'] == 0


def test_window_too_short_for_the_maximum_age_is_not_a_violation(run):
    manifest = MANIFEST.replace('publisher: /detector, max_age_s: 0.5',
                                'publisher: /detector, max_age_s: 20')
    result = run(robot(tf=(links(), found(0))), manifest)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert ('object: a window of 15 s is too short to tell whether it was too old; try one of 200 s'
            in result.out)


def test_tf_that_the_tool_could_not_listen_to_is_not_checked(run):
    unheard = {**transforms(0), 'problem': 'it was not installed'}
    result = run(robot(tf=(unheard,)))

    assert check(result, 'link1')['status'] == 'not_run'
    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'


def test_frames_of_a_dead_node_are_its_symptoms(run):
    result = run(robot(without='/state', grasp=0, tf=(found(),), static=transforms(0)))

    assert causes(result) == [('dead_node', '/state', None, 'confirmed')]
    assert {'camera', 'link1', 'link2', '/grasp'} <= failed(result)
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert 'link1, link2 never arrived' in result.out


def test_frames_of_a_node_without_its_publisher_are_symptoms_of_that(run):
    lacking = [e for e in ENDPOINTS
               if (e['kind'], e['node'], e['topic']) != ('publisher', '/state', '/tf')]
    result = run(robot(tf=(found(),), endpoints=lacking))

    assert result.report['answer']['outcome'] == "I don't know"
    assert result.report['answer']['unexplained_violations'] == ['M13']
    assert 'link1, link2 never arrived\n     downstream of M13' in result.out


def test_hung_node_that_only_publishes_frames_is_a_suspected_dead_node(run):
    result = run(robot(tf=(found(),), responding={'/state': False}))

    assert causes(result) == [('dead_node', '/state', None, 'suspected')]
    assert 'link1, link2 never arrived, and /state does not answer parameter calls' in result.out


def test_node_whose_frames_arrive_is_not_dead(run):
    # /detector publishes nothing but its frame, on a topic that it shares.
    manifest = MANIFEST.replace(
        '  /tf:', '  /found: {publishers: [/detector], min_rate_hz: 5}\n  /tf:')
    more = [*ENDPOINTS, endpoint('publisher', '/detector', '/found')]
    result = run(robot(endpoints=more, responding={'/detector': False}), manifest)

    assert causes(result) == [('slow_publisher', '/detector', '/found', 'suspected')]


def test_frame_without_a_known_publisher_blames_nobody(run):
    manifest = MANIFEST.replace(' publisher: /detector,', '')
    result = run(robot(tf=(links(),)), manifest)

    assert result.report['answer']['outcome'] == "I don't know"
    assert '/tf does not have exactly one known publisher, so nobody can be blamed' in result.out


def test_camera_fault_does_not_make_the_links_a_second_cause(run):
    # Without grasps, the arm slows down too, which makes the links stale.
    for joints, tf in ((50, (links(), found(0))), (0, (links(0), found(0)))):
        result = run(robot(image=0, grasp=0, joints=joints, tf=tf))

        assert causes(result) == [('slow_publisher', '/camera', '/image', 'confirmed')]
        assert result.report['answer']['outcome'] == 'diagnosed'


def test_stale_frames_behind_healthy_topics_are_a_second_cause(run):
    # /joints is healthy, so the camera's fault can't have reached /state.
    result = run(robot(image=0, grasp=0, tf=(links(0.2), found(0))))

    assert [c['location'] for c in result.report['answer']['root_causes']] == [
        '/state', '/state', '/camera']


def test_slow_topic_behind_a_healthy_one_is_a_second_cause(run):
    # /grasp is healthy, so the slow camera can't be why /joints is slow.
    result = run(robot(image=10, joints=10))

    assert causes(result) == [
        ('slow_publisher', '/camera', '/image', 'confirmed'),
        ('slow_publisher', '/arm', '/joints', 'suspected')]


def test_closed_loop_with_nothing_wrong_outside_it_is_unexplained(run):
    result = run(robot(grasp=5, joints=5, tf=(links(0.2), found())))

    answer = result.report['answer']
    assert answer['outcome'] == "I don't know" and answer['root_causes'] == []
    assert failed(result) == {'/grasp', '/joints', 'link1', 'link2'}
    assert result.report['rules_answer']['loops'] == [answer['unexplained_violations']]
    assert result.out.count('form a closed loop, so any of them may have caused the others') == 3
    assert result.out.startswith("I don't know: checks failed")


def test_closed_loop_behind_a_dead_node_is_a_symptom(run):
    result = run(robot(without='/camera', image=0, grasp=5, joints=5,
                       tf=(links(0.2), found(0))))

    assert causes(result) == [('dead_node', '/camera', None, 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert len(result.report['answer']['root_causes'][0]['should_recover']) == 7


def test_fault_beside_an_unexplained_loop_is_partly_diagnosed(run):
    manifest = MANIFEST.replace('subscribers: [/detector]', 'subscribers: []').replace(
        '  /tf:', '  /other: {publishers: [/camera], min_rate_hz: 5}\n  /tf:')
    more = [*ENDPOINTS, endpoint('publisher', '/camera', '/other')]
    both = robot(grasp=5, joints=5, tf=(links(0.2), found()), endpoints=more)
    both['topics']['/other'] = heard(1)
    result = run(both, manifest)

    assert causes(result) == [('slow_publisher', '/camera', '/other', 'confirmed')]
    assert result.report['answer']['outcome'] == 'partly diagnosed'
    assert 'Unexplained\n' in result.out and 'form a closed loop' in result.out


def test_only_node_in_a_silent_loop_that_does_not_answer_is_a_suspected_dead_node(run):
    silent = dict(grasp=0, joints=0, tf=(links(0), found()))
    result = run(robot(**silent, responding={'/arm': False}))

    assert causes(result) == [('dead_node', '/arm', None, 'suspected')]
    assert result.report['answer']['outcome'] == 'diagnosed'

    two = run(robot(**silent, responding={'/arm': False, '/planner': False}))
    assert two.report['answer']['outcome'] == "I don't know"


def test_second_cause_behind_healthy_topics_is_only_suspected(run):
    # /grasp keeps its rate, but the camera's fault may have changed what it says.
    result = run(robot(image=0, joints=0, tf=(links(0), found(0))))

    assert causes(result) == [
        ('slow_publisher', '/camera', '/image', 'confirmed'),
        ('slow_publisher', '/arm', '/joints', 'suspected')]


def test_stale_frame_behind_an_input_that_stalled_is_only_suspected(run):
    # /image still meets its minimum on average.
    stalled = robot(tf=(links(), together(
        found(end_s=5), found(start_s=7.3))))
    images = heard(30, end_s=5)
    images['messages'] += heard(
        30, start_s=7.3, first=images['messages'][-1][2] + 1)['messages']
    stalled['topics']['/image'] = images
    held = stalled['topics']['/tf']
    objects = [m for m, t in zip(held['messages'], held['transforms']) if t[0][1] == 'object']
    for number, message in enumerate(objects):
        message[2] = 5000 + number
    result = run(stalled)

    assert frame_causes(result) == [('stale_tf', '/detector', 'object', 'suspected')]


def test_unlisted_frames_do_not_hide_what_the_tool_missed(run):
    # Nobody knows who sent `extra`, whose numbers happen to fill the gap.
    result = run(robot(tf=(
        links(lost=lambda t: 3 < t < 9), found(), transforms(50, 'extra'))))

    assert check(result, 'link1')['missed'] == 300
    assert check(result, 'link1')['status'] == 'not_run'


def test_frame_that_stopped_until_its_publisher_restarted_is_stale(run):
    restarted = links(start_s=11, first=1)
    result = run(robot(tf=(links(end_s=3), restarted, found())))

    assert check(result, 'link1')['over_limit_share'] == pytest.approx(7.5 / 15, abs=0.01)
    assert frame_causes(result)[0][:3] == ('stale_tf', '/state', 'link1')


def test_frame_that_first_came_a_little_late_asks_for_a_longer_window(run):
    result = run(robot(tf=(links(), found(start_s=1.6))))

    assert ('object: a window of 15 s is too short to tell whether it was too old; '
            'try one of 17 s') in result.out


def test_loop_with_a_second_node_that_does_not_answer_blames_nobody(run):
    # /planner still published a little, but may have hung since.
    result = run(robot(grasp=5, joints=0, tf=(links(0), found()),
                       responding={'/arm': False, '/planner': False}))

    assert result.report['answer']['outcome'] == "I don't know"


SHARED_GRASP = [*ENDPOINTS, endpoint('publisher', '/arm', '/grasp')]
SILENT_LOOP = dict(grasp=0, joints=0, tf=(links(0), found()))


def test_hung_node_on_a_shared_topic_breaks_its_loop(run):
    # /standby publishes nothing else, so only the shared topic shows that it has hung.
    more = [*ENDPOINTS, endpoint('publisher', '/standby', '/grasp')]
    hung = robot(**SILENT_LOOP, endpoints=more)
    hung['nodes'].append('/standby')
    hung['responding']['/standby'] = False
    result = run(hung)

    assert causes(result) == [('dead_node', '/standby', None, 'suspected')]
    assert result.report['answer']['outcome'] == 'diagnosed'


def test_loop_whose_shared_topic_has_a_second_hung_node_blames_nobody(run):
    # /planner is known to have hung only from /grasp, which /arm publishes too.
    result = run(robot(**SILENT_LOOP, endpoints=SHARED_GRASP,
                       responding={'/arm': False, '/planner': False}))

    assert result.report['answer']['outcome'] == "I don't know"
    assert causes(result) == []


def test_unanswered_publisher_of_an_unchecked_topic_in_a_loop_counts_as_a_second_one(run):
    # /grasp is too slow, but with two publishers nobody knows how many messages were missed.
    more = [*ENDPOINTS, endpoint('publisher', '/standby', '/grasp')]
    hung = robot(grasp=5, joints=0, tf=(links(0), found()), endpoints=more,
                 responding={'/arm': False, '/planner': False, '/standby': True})
    hung['nodes'].append('/standby')
    result = run(hung)

    assert result.report['answer']['outcome'] == "I don't know"
    assert causes(result) == []


def parent_check(result, frame):
    (found,) = [m for m in result.report['measurements']
                if m['check'] == 'frame_parent' and m['frame'] == frame]
    return found


def test_moving_frame_under_a_wrong_parent_is_an_unexplained_violation(run):
    result = run(robot(tf=(links(50, 'link1', parent='wrong'), links(50, 'link2'), found())))

    assert result.report['answer']['root_causes'] == []
    assert result.out == """\
I don't know: checks failed, but no known fault explains them.
Answered by: the rules

Unexplained
  M24 (confirmed): link1 arrived under the parent wrong, not world
     measured: wrong, expected: world
     manifest: frames: link1 (parent: world)
     why: no known fault gives a frame another parent, and a transform does not say which node \
sent it

Checks: 1 failed, 24 passed
"""


def test_static_frame_under_a_wrong_parent_is_a_violation(run):
    moved = transforms(1, 'camera', parent='wrong', start_s=-1, end_s=0)
    result = run(robot(static=moved))

    assert result.report['answer']['outcome'] == "I don't know"
    assert 'camera arrived under the parent wrong, not world' in result.out
    assert check(result, 'camera')['status'] == 'passed'


def test_frame_under_the_expected_and_other_parents_is_a_violation_that_names_them_all(run):
    others = links(50, 'link1', parent='wrong'), links(50, 'link1', parent='odd')
    result = run(robot(tf=(links(), *others, found())))

    assert result.report['answer']['outcome'] == "I don't know"
    assert parent_check(result, 'link1')['parents'] == ['odd', 'world', 'wrong']
    assert 'link1 arrived under the parents odd and world and wrong, not only world' in result.out


def test_both_parents_in_one_message_are_seen(run):
    both = links()
    for held in both['transforms']:
        held.append(['wrong', *held[0][1:]])
    result = run(robot(tf=(both, found())))

    assert parent_check(result, 'link1')['parents'] == ['world', 'wrong']


def test_parent_on_the_other_tf_topic_counts_too(run):
    result = run(robot(static=together(
        STORED, transforms(1, 'link1', parent='wrong', start_s=-1, end_s=0))))

    assert parent_check(result, 'link1')['parents'] == ['world', 'wrong']


def test_leading_slash_does_not_hide_a_wrong_parent(run):
    result = run(robot(tf=(links(50, 'link1', parent='/wrong'), links(50, 'link2'), found())))

    assert failed(result) == {'link1'}


def test_frame_without_a_parent_name_is_a_violation(run):
    result = run(robot(tf=(links(50, 'link1', parent=''), links(50, 'link2'), found())))

    assert 'link1 arrived under the parent (no name), not world' in result.out


def test_frame_without_a_parent_in_the_manifest_gets_no_parent_check(run):
    result = run(robot(tf=(links(50, parent='wrong'), found())),
                 MANIFEST.replace('parent: world, child: link1', 'child: link1'))

    assert [m['frame'] for m in result.report['measurements'] if m['check'] == 'frame_parent'] == [
        'camera', 'object', 'link2']


def test_frame_that_never_arrived_gets_no_parent_check(run):
    result = run(robot(tf=(links(50, 'link1'), found())))

    assert [m['frame'] for m in result.report['measurements'] if m['check'] == 'frame_parent'] == [
        'camera', 'object', 'link1']


def test_stale_frame_under_a_wrong_parent_shows_both(run):
    result = run(robot(tf=(links(), found(1, parent='wrong'))))

    assert frame_causes(result) == [('stale_tf', '/detector', 'object', 'confirmed')]
    assert result.report['answer']['outcome'] == 'partly diagnosed'
    assert 'object was older than 0.5 s' in result.out
    assert 'object arrived under the parent wrong, not camera' in result.out


def test_wrong_parent_is_neither_a_symptom_nor_a_cause(run):
    # The links lead to /grasp, and the dead camera to the object.
    wrong = links(parent='wrong'), found(1, parent='wrong')
    result = run(robot(without='/camera', image=0, grasp=5, tf=wrong))

    assert causes(result) == [('dead_node', '/camera', None, 'confirmed')]
    parents = [parent_check(result, frame)['id'] for frame in ('object', 'link1', 'link2')]
    assert result.report['answer']['unexplained_violations'] == parents
    assert not any(i in d['measurement'] or i in d['reason'] for i in parents
                   for d in result.report['rules_answer']['dismissed_symptoms'])
