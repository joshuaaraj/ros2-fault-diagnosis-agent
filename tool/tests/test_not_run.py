"""What the tool couldn't check: it says so and why, so that silence isn't read as health."""
import pytest

from conftest import (
    MANIFEST, PUBLISHER, RELIABILITY, SUBSCRIBER, causes, endpoint, heard, pair, recording,
    transforms)

FRAMES = MANIFEST + """\
frames:
  - {child: base, publisher: /talker, static: true}
  - {child: arm, publisher: /talker, max_age_s: 0.5}
  - {child: hand, publisher: /talker, max_age_s: 0.5}
"""
TF = endpoint('publisher', '/talker', '/tf', type='tf2_msgs/msg/TFMessage')
TF_STATIC = endpoint('publisher', '/talker', '/tf_static', type='tf2_msgs/msg/TFMessage',
                     durability='transient_local')
CLOCK = endpoint('publisher', '/simulator', '/clock', type='rosgraph_msgs/msg/Clock')


def nameless(*endpoints):
    """These endpoints, as Fast DDS shows them to a tool that doesn't share the target's IPC."""
    return [dict(e, node=None) for e in endpoints]


def deaf(endpoints=(PUBLISHER, SUBSCRIBER), **options):
    """A recording in which no topic was heard."""
    topics = {e['topic']: transforms(0) if e['topic'].startswith('/tf') else heard(0)
              for e in endpoints if e['kind'] == 'publisher'}
    return recording(endpoints=endpoints, topics=topics, rosout=False, **options)


def statuses(result):
    return {m['id']: m['status'] for m in result.report['measurements']}


def status(result, check, **fields):
    (found,) = {m['status'] for m in result.report['measurements']
                if m['check'] == check and fields.items() <= m.items()}
    return found


def test_system_that_can_not_be_heard_is_not_checked_and_has_no_dead_nodes(run):
    result = run(deaf(nameless(PUBLISHER, SUBSCRIBER, TF, TF_STATIC), nodes=[]), FRAMES)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert causes(result) == [] and result.report['answer']['unexplained_violations'] == []
    assert result.out == """\
Couldn't check the system: no messages received.
Answered by: the rules
What to do: let this tool share the system's IPC namespace, as Fast DDS sends messages through \
shared memory on one machine. For a system in Docker, start its container with --ipc shareable \
and this tool with --ipc container:<name>.

Not checked
  the graph shows publishers and subscribers without the names of their nodes:
     nodes: M1 /talker, M2 /listener
     publishers: M3 /talker on /chatter
     subscribers: M4 /listener on /chatter
  no messages were received on any topic, although publishers are listed:
     rates: M5 /chatter
     frames: M6 base
     frame ages: M7 arm, M8 hand

Checks: 0 failed, 0 passed, 8 not run
"""


def test_nodes_are_still_checked_if_they_are_visible_but_nothing_is_received(run):
    result = run(deaf())

    assert statuses(result) == {
        'M1': 'passed', 'M2': 'passed', 'M3': 'passed', 'M4': 'passed', 'M5': 'not_run'}
    assert result.out.startswith("Couldn't check the system: no messages received.\n")
    assert '--ipc' in result.out


NOT_ANSWERING = 'Visible, but did not answer a parameter call: '


def test_nodes_that_did_not_answer_are_named_if_nothing_is_received(run):
    result = run(deaf(responding={'/talker': False}))

    assert causes(result) == [] and result.report['answer']['unexplained_violations'] == []
    assert status(result, 'min_rate') == 'not_run'
    assert result.report['notes']['unanswered_nodes'] == ['/talker']
    assert result.out.startswith("""\
Couldn't check the system: no messages received.
Answered by: the rules
What to do: let this tool share the system's IPC namespace, as Fast DDS sends messages through \
shared memory on one machine. For a system in Docker, start its container with --ipc shareable \
and this tool with --ipc container:<name>.
Visible, but did not answer a parameter call: /talker. This is not a fault by itself: a node may \
have hung, be busy or never spin, or the call may have been lost like the messages.

Not checked
""")


def test_every_node_that_did_not_answer_is_named_even_if_it_is_not_in_the_manifest(run):
    result = run(deaf(nodes=['/talker', '/other', '/listener'],
                      responding={'/talker': False, '/other': False}))

    assert NOT_ANSWERING + '/other, /talker. ' in result.out


def test_nodes_that_did_not_answer_are_named_beside_a_diagnosis_too(run):
    other = endpoint('publisher', '/other', '/other')
    result = run(deaf([SUBSCRIBER, other], nodes=['/listener', '/other'],
                      responding={'/other': False}))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert NOT_ANSWERING + '/other. ' in result.out


def test_node_that_could_not_be_asked_is_not_named_as_one_that_did_not_answer(run):
    alone = run(deaf(responding={'/talker': None}))
    beside = run(deaf(responding={'/talker': None, '/listener': False}))

    assert alone.report['notes']['unanswered_nodes'] == []
    assert alone.out == run(deaf()).out
    assert NOT_ANSWERING + '/listener. ' in beside.out


def test_nodes_that_did_not_answer_are_not_named_if_something_is_received(run):
    result = run(recording(responding={'/listener': False}))

    assert result.report['notes']['unanswered_nodes'] == ['/listener']
    assert result.out == run(recording()).out


def test_one_visible_node_does_not_make_the_hidden_ones_look_dead(run):
    # Such as one that runs beside the tool, while the rest doesn't share its IPC.
    visible = endpoint('publisher', '/listener', '/rosout')
    result = run(deaf([*nameless(PUBLISHER, SUBSCRIBER), visible], nodes=['/listener']))

    assert causes(result) == []
    assert statuses(result) == {
        'M1': 'not_run', 'M2': 'passed', 'M3': 'not_run', 'M4': 'not_run', 'M5': 'not_run'}


def test_check_that_does_not_need_messages_gives_no_hint_about_them(run):
    result = run(deaf(qos_pairs=[pair(PUBLISHER, SUBSCRIBER, 'WARNING: unknown;', 'warning')]),
                 MANIFEST.replace('    min_rate_hz: 5\n', ''))

    assert result.out.startswith('No fault found, but checks incomplete.')
    assert '--ipc' not in result.out


def test_violation_is_still_diagnosed_if_nothing_is_received(run):
    other = endpoint('publisher', '/other', '/other')
    result = run(deaf([SUBSCRIBER, other], nodes=['/listener', '/other']))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert result.out.startswith("""\
Diagnosed: /talker is a dead node.
Blamed by: the rules
Couldn't check everything: no messages received.
What to do: let this tool share""")


def test_incompatible_qos_is_still_found_if_no_node_is_visible(run):
    weak, strong = nameless(endpoint('publisher', '/talker', reliability='best_effort'), SUBSCRIBER)
    result = run(deaf([weak, strong], nodes=[], qos_pairs=[pair(weak, strong, RELIABILITY)]))

    assert result.report['answer']['outcome'] == "I don't know"
    assert result.out.startswith("I don't know: checks failed")
    assert 'why: the node on the wrong side was not discovered' in result.out
    assert "Couldn't check everything: no messages received." in result.out


def test_silent_topic_is_a_violation_if_another_one_is_heard(run):
    other = endpoint('publisher', '/talker', '/other')
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, other], rosout=False,
                           topics={'/chatter': heard(0), '/other': heard(10)}))

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]


def test_silence_without_any_publisher_is_a_violation(run):
    # Every node has a log, and may have nothing to say there.
    log = endpoint('publisher', '/listener', '/rosout')
    result = run(deaf([SUBSCRIBER, log], nodes=['/listener']))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert status(result, 'min_rate') == 'failed'
    assert "Couldn't check" not in result.out


def test_healthy_system_whose_silent_topics_have_no_limit_has_no_fault(run):
    result = run(deaf(), 'nodes: [/talker]\ntopics: {/chatter: {publishers: [/talker]}}\n')

    # A limit that the manifest leaves out isn't checked, which is not worth a line.
    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.out.startswith('No fault found.')
    assert 'Not checked' not in result.out


MINE = 'its type my_msgs/msg/Mine is not installed beside this tool'
UNKNOWN = {'type': 'my_msgs/msg/Mine', 'problem': MINE, 'messages': []}
TWO_TOPICS = MANIFEST + '  /other: {publishers: [/talker], min_rate_hz: 5}\n'
OTHER = endpoint('publisher', '/talker', '/other')


def test_checks_with_the_same_reason_are_listed_together(run):
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, OTHER],
                           topics={'/chatter': UNKNOWN, '/other': UNKNOWN}), TWO_TOPICS)

    assert result.out == f"""\
No fault found, but checks incomplete.
Answered by: the rules

Not checked
  {MINE}:
     rates: M6 /chatter, M7 /other

Checks: 0 failed, 5 passed, 2 not run
"""


def test_uninstalled_type_is_the_reason_even_if_nothing_else_was_heard(run):
    result = run(recording(topics={'/chatter': UNKNOWN}, rosout=False))

    assert result.out.startswith('No fault found, but checks incomplete.')
    assert f'M5: the rate of /chatter is unknown: {MINE}' in result.out


def test_low_rates_whose_loss_can_not_be_measured_keep_their_values(run):
    seconds = [dict(e, node='/listener', gid='ff' + e['gid']) for e in (PUBLISHER, OTHER)]
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, OTHER, *seconds],
                           topics={'/chatter': heard(4), '/other': heard(2)}), TWO_TOPICS)

    assert """\
  it has several publishers, and ROS doesn't say which one sent a message:
     rates: M6 /chatter (4.00 Hz), M7 /other (2.00 Hz)
""" in result.out


def test_violation_is_still_diagnosed_beside_checks_that_could_not_run(run):
    result = run(recording(endpoints=[PUBLISHER, SUBSCRIBER, OTHER],
                           topics={'/chatter': heard(2), '/other': UNKNOWN}), TWO_TOPICS)

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert f'M7: the rate of /other is unknown: {MINE}' in result.out


def moving(tf, *more, chatter=10, **options):
    """A system with moving frames and a static one."""
    return recording(
        nodes=['/listener', '/simulator', '/talker'],
        endpoints=[PUBLISHER, SUBSCRIBER, TF, TF_STATIC, *more],
        topics={'/chatter': heard(chatter), '/tf': tf,
                '/tf_static': transforms(1, 'base', start_s=-1, end_s=0)}, **options)


# In simulated time, a stamp is far from when it was sent.
SIMULATED = transforms(50, 'arm', 'hand', stamp_age_s=10**9)


@pytest.mark.parametrize('clock', [CLOCK, dict(CLOCK, kind='subscriber')])
def test_only_frame_ages_are_not_checked_in_simulated_time(run, clock):
    result = run(moving(SIMULATED, clock), FRAMES)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert {status(result, 'max_age', frame=frame) for frame in ('arm', 'hand')} == {'not_run'}
    assert status(result, 'frame_arrives') == status(result, 'min_rate') == 'passed'
    assert ('M7, M8: arm, hand: the stamps are more than a day from when they were sent, and '
            'something uses /clock, so the age of a stamp is unknown\n' in result.out)


def test_frame_that_never_arrives_in_simulated_time_is_still_a_violation(run):
    result = run(moving(transforms(50, 'arm', stamp_age_s=10**9), CLOCK), FRAMES)

    assert [(c['fault_type'], c['frame']) for c in result.report['answer']['root_causes']] == [
        ('stale_tf', 'hand')]


def test_simulated_clock_that_vanished_during_the_window_counts_too(run):
    gone = {'t_s': 5.0, 'change': 'disappeared', 'endpoint': CLOCK}
    result = run(moving(SIMULATED, changes=[gone]), FRAMES)

    assert status(result, 'max_age', frame='arm') == 'not_run'


BROKE = {'t_s': 5.0, 'reason': 'it broke'}
STOPPED = 'this tool stopped listening early: it broke'


def test_silence_after_the_probe_stopped_is_no_fault(run):
    result = run(moving(transforms(50, 'arm', end_s=5), probe_stopped=BROKE, chatter=0),
                 FRAMES)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert f"""\
Not checked
  {STOPPED}:
     rates: M5 /chatter
     frame ages: M7 arm, M8 hand
""" in result.out
    # What came before still counts.
    assert status(result, 'frame_arrives') == 'passed'


def test_rate_that_was_high_enough_before_the_probe_stopped_passes(run):
    fast = run(recording(topics={'/chatter': heard(30, end_s=5)}, probe_stopped=BROKE))
    slow = run(recording(topics={'/chatter': heard(10, end_s=5)}, probe_stopped=BROKE))

    assert status(fast, 'min_rate') == 'passed'
    assert status(slow, 'min_rate') == 'not_run'
    assert STOPPED in slow.out


def test_probe_that_stopped_before_anything_was_heard_says_nothing_about_ipc(run):
    # /never is not in the recording at all, as the probe stopped before it appeared.
    result = run(deaf(probe_stopped=BROKE),
                 MANIFEST + '  /never: {min_rate_hz: 5}\n')

    assert result.out.startswith('No fault found, but checks incomplete.')
    assert '--ipc' not in result.out
    assert 'rates: M5 /chatter, M6 /never' in result.out


def test_dead_node_is_still_diagnosed_if_the_probe_stopped(run):
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER], probe_stopped=BROKE))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert result.out.startswith('Diagnosed: /talker is a dead node.')
    assert STOPPED in result.out


def test_recording_from_before_the_probe_could_stop_is_still_read(run):
    older = recording()
    del older['probe_stopped']
    assert run(older).report['answer']['outcome'] == 'no fault found'

    for odd in (3, {}, {'t_s': None, 'reason': 'it broke'}):
        result = run(recording(probe_stopped=odd))
        assert result.code == 2 and 'recording.json' in result.err


@pytest.mark.parametrize('stopped_s, expected', [(5, 'failed'), (1.2, 'not_run')])
def test_frame_that_was_too_old_before_the_probe_stopped_is_a_violation(run, stopped_s, expected):
    # Only 1.5 s, a tenth of the window, is long enough for a violation.
    old = transforms(50, 'arm', 'hand', stamp_age_s=3, end_s=stopped_s)
    result = run(moving(old, probe_stopped={'t_s': stopped_s, 'reason': 'it broke'}), FRAMES)

    assert status(result, 'max_age', frame='arm') == expected
    if expected == 'not_run':
        assert f'{STOPPED}, being old' not in result.out


def test_frame_that_was_fresh_until_the_probe_stopped_is_no_violation(run):
    result = run(moving(transforms(50, 'arm', 'hand', end_s=5), probe_stopped=BROKE), FRAMES)

    assert status(result, 'max_age', frame='arm') == 'not_run'
