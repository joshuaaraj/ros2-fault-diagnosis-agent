"""Sending rates: measured from what the probe heard, and corrected for what it missed."""
import pytest

from conftest import (
    MANIFEST, PUBLISHER, SUBSCRIBER, WINDOW_START_NS, causes, endpoint, heard, recording)

SECOND = endpoint('publisher', '/talker_2')


def rate(result, topic='/chatter'):
    (found,) = [r for r in result.report['rates'] if r['topic'] == topic]
    return found


def rate_check(result):
    (check,) = [m for m in result.report['measurements'] if m['check'] == 'min_rate']
    return check


def test_topic_below_its_minimum_rate_is_a_slow_publisher(run):
    result = run(recording(topics={'/chatter': heard(4)}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]
    assert result.out == """\
Diagnosed: /talker is a slow publisher on /chatter.
Blamed by: the rules
What to do: check the rate that /talker is set to publish /chatter at, and whether it is \
overloaded.

Evidence
  M5 (confirmed): /chatter is published at 4.00 Hz
     measured: 4.00 Hz, expected: at least 5 Hz
     manifest: topics./chatter.min_rate_hz: 5

Checks: 1 failed, 4 passed
"""


def test_rate_is_corrected_for_messages_that_the_tool_missed(run):
    result = run(recording(topics={
        '/chatter': heard(10, lost=lambda t: 3 < t < 4 or 6 < t < 13)}))

    assert result.report['answer']['outcome'] == 'no fault found'
    assert rate(result) == {
        'topic': '/chatter', 'rate_hz': 10.0, 'received': 70, 'lost': 80, 'doubtful': 0,
        'corrected': True, 'loss_unknown_because': None}
    assert rate_check(result)['reason'] == (
        '/chatter is published at 10.00 Hz, corrected for the 80 of 150 messages '
        'that this tool missed')


def test_messages_missed_across_the_edge_of_the_window_are_shared_out(run):
    result = run(recording(topics={
        '/chatter': heard(10, lost=lambda t: -0.5 < t < 0.5 or 14.7 < t < 15.3)}))

    assert rate(result)['rate_hz'] == 10.0
    assert rate(result)['lost'] == 8


def test_slow_publisher_that_was_also_missed_says_that_its_rate_was_corrected(run):
    result = run(recording(topics={'/chatter': heard(4, lost=lambda t: 3 < t < 4)}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]
    assert ('/chatter is published at 4.00 Hz, corrected for the 4 of 60 messages '
            'that this tool missed') in result.out


def test_difference_between_two_machines_clocks_does_not_matter(run):
    result = run(recording(topics={'/chatter': heard(10, clock_error_s=-3600)}))

    assert rate(result)['rate_hz'] == 10.0


def test_message_stored_from_before_the_window_does_not_count(run):
    stored = heard(1, start_s=-0.6, end_s=0.4)
    stored['messages'][0][1] -= 100 * 10**9
    result = run(recording(topics={'/chatter': stored}))

    assert rate(result)['rate_hz'] == 0.0


def test_silent_node_that_answers_is_a_slow_publisher(run):
    result = run(recording(topics={'/chatter': heard(0)}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]
    assert '/chatter is silent, although /talker answers parameter calls' in result.out
    assert 'measured: 0.00 Hz, expected: at least 5 Hz' in result.out


def test_silent_node_that_does_not_answer_is_a_suspected_dead_node(run):
    result = run(recording(topics={'/chatter': heard(0)}, responding={'/talker': False}))

    # It could also be busy, or never look at its calls.
    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]
    assert result.out.startswith('Diagnosed: /talker is a dead node (suspected).')
    assert '/chatter is silent, and /talker does not answer parameter calls' in result.out


def test_silent_node_that_could_not_be_asked_is_a_suspected_slow_publisher(run):
    result = run(recording(topics={'/chatter': heard(0)}, responding={'/talker': None}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]
    assert 'check whether /talker has stopped responding' in result.out


def test_node_that_publishes_but_does_not_answer_is_not_dead(run):
    healthy = run(recording(responding={'/talker': False}))
    assert healthy.report['answer']['outcome'] == 'no fault found'

    # It is silent on /chatter only.
    other = endpoint('publisher', '/talker', '/other')
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, other],
                           topics={'/chatter': heard(0), '/other': heard(10)},
                           responding={'/talker': False}))
    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]


def test_node_with_two_publishers_on_another_topic_was_heard_and_is_not_dead(run):
    two = [dict(endpoint('publisher', '/talker', '/other'), gid=gid) for gid in ('01', '02')]
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, *two],
                           topics={'/chatter': heard(0), '/other': heard(10)},
                           responding={'/talker': False}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]


def test_messages_that_may_come_from_a_node_that_left_are_no_sign_of_life(run):
    other = endpoint('publisher', '/talker', '/other')
    gone = {'t_s': 5.0, 'change': 'disappeared',
            'endpoint': endpoint('publisher', '/gone', '/other')}
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, other], changes=[gone],
                           topics={'/chatter': heard(0), '/other': heard(10, end_s=5)},
                           responding={'/talker': False}))

    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]


def test_slow_node_that_does_not_answer_is_only_suspected(run):
    # It may have hung in the middle of the window.
    result = run(recording(topics={'/chatter': heard(10, end_s=5)}, responding={'/talker': False}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]
    assert '/talker does not answer parameter calls' in result.out


def test_slow_node_that_never_answers_but_publishes_to_the_end_is_confirmed(run):
    # It has not hung: it may publish from a loop of its own, and never spin.
    result = run(recording(topics={'/chatter': heard(4)}, responding={'/talker': False}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]
    assert ('/chatter is published at 4.00 Hz, and /talker does not answer parameter calls, but '
            'it kept publishing to the end of the window') in result.out


def unanswering(run, chatter, minimum=5):
    """Return the label of the slow publisher of /chatter, which does not answer."""
    result = run(*with_minimum(
        recording(topics={'/chatter': chatter}, responding={'/talker': False}), minimum))
    ((*cause, label),) = causes(result)
    assert cause == ['slow_publisher', '/talker', '/chatter']
    assert ('kept publishing' in result.out) == (label == 'confirmed')
    return label


@pytest.mark.parametrize('last_s, label', [(13, 'confirmed'), (12.9, 'suspected')])
def test_silence_at_the_end_may_last_twice_the_usual_interval(run, last_s, label):
    chatter = numbered(*((last_s - i, 100 - i) for i in range(12)))

    assert unanswering(run, chatter) == label


def test_node_that_kept_its_minimum_rate_until_just_before_the_end_may_have_hung(run):
    # One message every 2 s is the minimum. Another was due at 13.4 s.
    chatter = numbered(*((1.4 + 2 * i, 100 + i) for i in range(6)))

    assert unanswering(run, chatter, minimum=0.5) == 'suspected'


@pytest.mark.parametrize('times, label', [((1, 7, 13), 'confirmed'), ((7, 13), 'suspected')])
def test_steady_pace_takes_three_messages_to_show(run, times, label):
    chatter = numbered(*((t, 100 + i) for i, t in enumerate(times)))

    assert unanswering(run, chatter) == label


def test_messages_that_the_tool_missed_do_not_excuse_a_longer_silence(run):
    # It sent one every 0.25 s until 14.4 s, and the tool missed every second one.
    chatter = heard(4, end_s=14.5, lost=lambda t: round(t * 4 - 0.5) % 2)

    assert unanswering(run, chatter) == 'suspected'


def test_messages_that_the_tool_missed_count_towards_the_rate_before_the_last_one(run):
    # Without those missed, it would seem too slow already before it stopped at 11.4 s.
    chatter = numbered(*((1.4 + 2 * i, 100 + i) for i in (0, 1, 4, 5)))

    assert unanswering(run, chatter, minimum=0.5) == 'suspected'


def test_hung_node_beside_another_publisher_of_a_shared_topic_is_still_dead(run):
    # Nobody knows which of the two published /shared.
    shared = [endpoint('publisher', node, '/shared') for node in ('/talker', '/listener')]
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, *shared],
                           topics={'/chatter': heard(0), '/shared': heard(10)},
                           responding={'/talker': False}))

    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]


def test_publisher_that_was_not_there_all_the_time_is_only_suspected(run):
    appeared = {'t_s': 9.0, 'change': 'appeared', 'endpoint': PUBLISHER}
    result = run(recording(topics={'/chatter': heard(10, start_s=9.0)}, changes=[appeared]))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]


def test_low_rate_with_several_publishers_is_not_checked(run):
    result = run(recording(endpoints=[PUBLISHER, SECOND, SUBSCRIBER],
                           topics={'/chatter': heard(4)}))

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert rate(result)['lost'] is None and not rate(result)['corrected']
    assert rate_check(result)['status'] == 'not_run'
    assert """\
Not checked
  M5: /chatter was received at 4.00 Hz, but how many messages this tool missed is unknown: \
it has several publishers, and ROS doesn't say which one sent a message
""" in result.out
    assert result.out.endswith('Checks: 0 failed, 4 passed, 1 not run\n')


def test_publisher_that_was_replaced_during_the_window_counts_as_a_second_one(run):
    gone = {'t_s': 5.0, 'change': 'disappeared', 'endpoint': dict(PUBLISHER, gid='ff')}
    result = run(recording(topics={'/chatter': heard(4)}, changes=[gone]))

    assert rate_check(result)['status'] == 'not_run'


def test_high_enough_rate_with_several_publishers_still_passes(run):
    result = run(recording(endpoints=[PUBLISHER, SECOND, SUBSCRIBER]))

    assert rate_check(result)['status'] == 'passed'


def test_silence_with_several_publishers_is_a_violation_but_blames_nobody(run):
    result = run(recording(endpoints=[PUBLISHER, SECOND, SUBSCRIBER], topics={}))

    assert causes(result) == []
    assert result.report['answer']['unexplained_violations'] == ['M5']


@pytest.mark.parametrize('answered, cause', [
    (True, ('slow_publisher', '/talker', '/chatter', 'confirmed')),
    (False, ('dead_node', '/talker', None, 'suspected')),
    (None, ('slow_publisher', '/talker', '/chatter', 'suspected')),
])
def test_silent_node_with_two_publishers_on_the_topic_is_judged_like_one_with_one(
        run, answered, cause):
    result = run(recording(endpoints=[PUBLISHER, dict(PUBLISHER, gid='ff'), SUBSCRIBER],
                           topics={}, responding={'/talker': answered}))

    assert causes(result) == [cause]


def test_two_silent_nodes_that_share_a_name_are_not_one_node(run):
    result = run(recording(nodes=['/listener', '/talker', '/talker'], topics={},
                           endpoints=[PUBLISHER, dict(PUBLISHER, gid='ff'), SUBSCRIBER],
                           responding={'/talker': None}))

    assert causes(result) == []


def shared_silence(*more, nodes=('/listener', '/talker', '/talker_2'), topics=None, **answers):
    """/talker and /talker_2 both publish /chatter, which is silent."""
    return recording(
        nodes=nodes, endpoints=[PUBLISHER, SECOND, SUBSCRIBER, *more], topics=topics or {},
        responding={f'/{node}': answered for node, answered in answers.items()})


def test_only_hung_node_of_several_on_a_silent_topic_is_a_suspected_dead_node(run):
    result = run(shared_silence(talker=False))

    # /talker_2 may be a standby that is meant to be silent.
    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert ('/chatter is silent, and /talker does not answer parameter calls; '
            '/talker_2 answers, but sent nothing on it either') in result.out


def test_silent_topic_whose_several_nodes_all_answer_blames_nobody(run):
    result = run(shared_silence())

    assert causes(result) == []
    assert ('/chatter is silent, although /talker and /talker_2 answer parameter calls'
            in result.out)


def test_two_hung_nodes_on_a_silent_topic_are_named_but_not_blamed(run):
    result = run(shared_silence(talker=False, talker_2=False))

    assert causes(result) == []
    assert ('/chatter is silent, and /talker and /talker_2 do not answer parameter calls'
            in result.out)


OTHER = endpoint('publisher', '/talker_2', '/other')


@pytest.mark.parametrize('unclear', [
    # An undiscovered publisher, one that couldn't be asked, and one that was heard elsewhere.
    shared_silence(endpoint('publisher', None), talker=False),
    shared_silence(talker=False, talker_2=None),
    shared_silence(OTHER, topics={'/other': heard(10)}, talker=False, talker_2=False),
])
def test_hung_node_is_named_but_not_blamed_if_another_publisher_is_unclear(run, unclear):
    result = run(unclear)

    assert causes(result) == []
    assert '/chatter is silent, and /talker' in result.out
    assert 'not answer parameter calls' in result.out


def test_node_that_was_heard_elsewhere_is_not_the_hung_one(run):
    result = run(shared_silence(OTHER, topics={'/other': heard(10)}, talker_2=False))

    assert causes(result) == []
    assert '/talker_2 does not answer parameter calls' in result.out


def test_hung_node_is_one_cause_of_a_shared_silent_topic_and_its_own(run):
    own = endpoint('publisher', '/talker', '/own')
    result = run(shared_silence(own, talker=False),
                 MANIFEST + '  /own: {publishers: [/talker], min_rate_hz: 5}\n')

    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]
    assert len(result.report['answer']['root_causes'][0]['evidence']) == 2


def test_sequence_numbers_that_do_not_fit_one_publisher_are_not_used(run):
    restarted = heard(4)
    for row in restarted['messages'][30:]:
        row[2] -= 100
    unnumbered = heard(4)
    for row in unnumbered['messages']:
        row[2] = None
    for topic in (restarted, unnumbered):
        result = run(recording(topics={'/chatter': topic}))
        assert rate_check(result)['status'] == 'not_run'


def test_topic_that_the_tool_could_not_listen_to_is_not_checked(run):
    problem = {'type': 'my_msgs/msg/Mine', 'problem': 'my_msgs is not installed', 'messages': []}
    result = run(recording(topics={'/chatter': problem}))

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert rate(result)['rate_hz'] is None
    assert 'M5: the rate of /chatter is unknown: my_msgs is not installed' in result.out


def test_every_topic_has_a_rate_but_only_a_minimum_makes_a_check(run):
    result = run(recording(topics={'/chatter': heard(10), '/extra': heard(2)}),
                 manifest=MANIFEST.replace('    min_rate_hz: 5\n', ''))

    assert rate(result, '/extra')['rate_hz'] == 2.0
    assert not [m for m in result.report['measurements'] if m['check'] == 'min_rate']


def test_header_stamps_do_not_change_the_diagnosis(run):
    stamped = heard(10)
    for row in stamped['messages']:
        row[3] = WINDOW_START_NS - 10**12
    plain, old = run(recording()), run(recording(topics={'/chatter': stamped}))

    assert plain.report['measurements'] == old.report['measurements']


@pytest.mark.parametrize('broken', [
    {'messages': []}, {'type': 'x', 'problem': None, 'messages': [[1, 2, 3]]},
    {'type': 'x', 'problem': None, 'messages': [[None, 2, 3, None]]}])
def test_malformed_messages_give_a_clear_error(run, broken):
    result = run(recording(topics={'/chatter': broken}))

    assert result.code == 2 and 'recording.json' in result.err


def test_silence_between_unnumbered_messages_is_still_silence(run):
    unnumbered = heard(10, lost=lambda t: 0 < t < 15)
    for row in unnumbered['messages']:
        row[2] = None
    result = run(recording(topics={'/chatter': unnumbered}))

    assert rate_check(result)['status'] == 'failed'
    assert rate(result)['lost'] is None and rate(result)['rate_hz'] == 0.0


def test_several_publishers_with_different_clocks_are_counted_by_arrival(run):
    both = heard(30)
    both['messages'] += heard(1, clock_error_s=100)['messages']
    result = run(recording(endpoints=[PUBLISHER, SECOND, SUBSCRIBER], topics={'/chatter': both}))

    assert rate(result)['rate_hz'] == 31.0
    assert rate_check(result)['status'] == 'passed'


def with_minimum(recorded, minimum, window_s=15.0):
    """Return the arguments to diagnose /chatter with a low minimum rate."""
    return ({**recorded, 'window_s': window_s},
            MANIFEST.replace('min_rate_hz: 5', f'min_rate_hz: {minimum}'))


@pytest.mark.parametrize('start_s', [-12.5 + i / 4 for i in range(34)])
def test_healthy_low_rate_blames_nobody_wherever_the_window_starts(run, start_s):
    chatter = heard(0.12, start_s=start_s, end_s=30)
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.1))

    assert not [m for m in result.report['measurements'] if m['status'] == 'failed']


def test_window_too_short_for_the_minimum_says_how_long_it_must_be(run):
    # Messages at -1, 7.33 and 15.67 s: only one falls into the window.
    chatter = heard(0.12, start_s=-1 - 0.5 / 0.12, end_s=20)
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.1))

    assert rate_check(result)['status'] == 'not_run'
    assert """\
Not checked
  M5: /chatter is published at 0.07 Hz, but a window of 15 s is too short to tell that from \
the minimum of 0.1 Hz; try one of 60 s
""" in result.out


def test_low_rate_clearly_below_its_minimum_is_a_slow_publisher(run):
    chatter = heard(0.05, start_s=-10, end_s=70)
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.1, window_s=60.0))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]


def test_silence_too_short_to_expect_a_message_is_not_checked(run):
    result = run(*with_minimum(recording(topics={'/chatter': heard(0)}), 0.1, window_s=5.0))

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert rate_check(result)['status'] == 'not_run'
    assert ('/chatter is silent, but a window of 5 s is too short to tell that from the minimum '
            'of 0.1 Hz; try one of 20 s') in result.out


def test_silence_where_a_message_was_due_is_still_a_violation(run):
    result = run(*with_minimum(recording(topics={'/chatter': heard(0)}), 0.1, window_s=20.0))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]


def test_each_of_several_publishers_may_have_just_missed_the_window(run):
    # At 0.05 Hz each, the two meet the minimum, and either can be silent for almost 20 s.
    both = [PUBLISHER, SECOND, SUBSCRIBER]
    short = run(*with_minimum(recording(endpoints=both, topics={}), 0.1))
    long = run(*with_minimum(recording(endpoints=both, topics={}), 0.1, window_s=40.0))

    assert rate_check(short)['status'] == 'not_run'
    assert 'try one of 40 s' in short.out
    assert rate_check(long)['status'] == 'failed'


def test_one_message_too_few_is_not_a_violation_in_a_long_window_either(run):
    chatter = heard(0.0601, start_s=-1, end_s=110)
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.07, window_s=100.0))

    assert rate(result)['received'] == 6
    assert rate_check(result)['status'] == 'not_run'


def numbered(*messages):
    """Return a probed topic with these messages, each a time in seconds and a sequence number."""
    chatter = heard(0)
    chatter['messages'] = [
        [WINDOW_START_NS + round(t_s * 1e9) + 10**6, WINDOW_START_NS + round(t_s * 1e9),
         number, None] for t_s, number in messages]
    return chatter


@pytest.mark.parametrize('second_number', [103, 500])
def test_gap_between_the_only_two_messages_does_not_count_as_missed(run, second_number):
    # Two publishers at 0.09 Hz each, of which the graph shows one.
    chatter = numbered((5, 100), (6, second_number))
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.2))

    assert rate_check(result)['status'] == 'not_run'
    assert rate(result) == {
        'topic': '/chatter', 'rate_hz': 0.133, 'received': 2, 'lost': 0,
        'doubtful': second_number - 101, 'corrected': False, 'loss_unknown_because': None}
    assert '26.73' not in result.out
    assert (f'M5: /chatter is published at 0.13 Hz or more, not counting {second_number - 101} '
            'that its sequence numbers skip: this tool may have missed them, or the gap lies '
            'between two publishers') in result.out


@pytest.mark.parametrize('messages', [
    [(1, 100), (6, 101), (11, 102), (12, 500)],    # The second publisher comes last,
    [(1, 100), (2, 500), (7, 501), (12, 502)],     # or first.
    [(5, 100), (6, 500), (7, 900)],                # Three publishers, one message each.
])
def test_gap_that_does_not_fit_the_pace_of_one_publisher_does_not_count(run, messages):
    result = run(*with_minimum(recording(topics={'/chatter': numbered(*messages)}), 0.5))

    assert rate_check(result)['status'] == 'not_run'
    assert rate(result)['lost'] == 0


def test_enough_received_messages_pass_whatever_a_doubtful_gap_means(run):
    chatter = heard(10)
    for row in chatter['messages'][80:]:
        row[2] += 1000
    result = run(recording(topics={'/chatter': chatter}))

    assert rate_check(result)['status'] == 'passed'
    assert rate(result)['rate_hz'] == 10.0 and rate(result)['doubtful'] == 1000


def test_rate_too_low_even_with_its_doubtful_messages_is_a_violation(run):
    chatter = heard(2)
    for row in chatter['messages'][16:]:
        row[2] += 3
    result = run(recording(topics={'/chatter': chatter}))

    assert rate(result)['doubtful'] == 3
    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]


def test_window_missed_between_the_only_two_messages_is_not_silence(run):
    result = run(recording(topics={'/chatter': numbered((-0.5, 100), (15.5, 260))}))

    assert rate_check(result)['status'] == 'not_run'
    assert '/chatter is silent' not in result.out


@pytest.mark.parametrize('lost', [
    lambda t: -0.8 < t < 15.3,          # All but a few, in one long gap.
    lambda t: round(t * 10) % 2,        # Every second one, so that no two are consecutive.
    lambda t: round(t * 10) % 10 > 1,   # Many short gaps.
])
def test_rate_of_one_publisher_is_corrected_however_its_messages_were_missed(run, lost):
    result = run(recording(topics={'/chatter': heard(10, lost=lost)}))

    assert rate(result)['rate_hz'] == pytest.approx(10, abs=0.1)
    assert rate(result)['corrected'] and rate(result)['doubtful'] == 0


def test_low_rate_is_corrected_with_only_a_few_messages_to_compare(run):
    chatter = numbered((1, 100), (6, 101), (16, 103))
    result = run(*with_minimum(recording(topics={'/chatter': chatter}), 0.2))

    assert rate(result)['lost'] == 1
    assert rate_check(result)['status'] == 'passed'
