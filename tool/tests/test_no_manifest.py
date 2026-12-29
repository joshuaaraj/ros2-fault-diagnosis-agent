"""Without a manifest, the tool says what the graph proves and suspects what looks wrong."""
import pytest

from conftest import (
    DURABILITY, PUBLISHER, RELIABILITY, SUBSCRIBER, causes, endpoint, heard, pair, recording,
    together, transforms)

WEAK_PUBLISHER = endpoint('publisher', '/talker', reliability='best_effort')


def test_healthy_system_has_no_fault(run):
    result = run(recording(qos_pairs=[pair(PUBLISHER, SUBSCRIBER)]), manifest=None)

    assert result.code == 0
    assert result.report['manifest'] is None
    assert result.report['answer']['outcome'] == 'no fault found'
    assert causes(result) == []
    assert result.out.startswith('No fault found.')
    # There is no manifest for anything to be missing from.
    assert 'Not in the manifest' not in result.out


def test_qos_mismatch_is_confirmed_as_one_cause_that_names_both_sides(run):
    result = run(recording(endpoints=[WEAK_PUBLISHER, SUBSCRIBER],
                           qos_pairs=[pair(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY)]),
                 manifest=None)

    assert causes(result) == [('qos_mismatch', ['/talker', '/listener'], '/chatter', 'confirmed')]
    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['topics./chatter.reliability']
    assert result.out.startswith(
        'Diagnosed: /talker and /listener have a QoS mismatch on /chatter.\n')
    assert 'topics./chatter.reliability would settle' in result.out


def test_two_incompatible_settings_of_one_pair_are_one_cause(run):
    greedy = endpoint('subscriber', '/listener', durability='transient_local')
    result = run(recording(endpoints=[WEAK_PUBLISHER, greedy],
                           qos_pairs=[pair(WEAK_PUBLISHER, greedy, RELIABILITY + DURABILITY)]),
                 manifest=None)

    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['topics./chatter.reliability', 'topics./chatter.durability']


def test_qos_mismatch_with_an_undiscovered_node_names_nobody(run):
    nameless = dict(SUBSCRIBER, node=None)
    result = run(recording(endpoints=[WEAK_PUBLISHER, nameless],
                           qos_pairs=[pair(WEAK_PUBLISHER, nameless, RELIABILITY)]),
                 manifest=None)

    assert causes(result) == []
    assert result.report['answer']['outcome'] == "I don't know"
    assert 'was not discovered' in result.out


def test_qos_mismatch_explains_the_topics_after_it(run):
    onward = endpoint('publisher', '/listener', '/onward', deadline_ns=100_000_000)
    result = run(recording(endpoints=[WEAK_PUBLISHER, SUBSCRIBER, onward],
                           qos_pairs=[pair(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY)],
                           topics={'/chatter': heard(10)}), manifest=None)

    assert [c[0] for c in causes(result)] == ['qos_mismatch']
    (cause,) = result.report['answer']['root_causes']
    assert len(cause['should_recover']) == 1


def left(node, *endpoints, t_s=5.2):
    """What the recording says of a node that left the graph during the window."""
    return [{'t_s': t_s, 'change': 'disappeared', 'node': node},
            *({'t_s': t_s, 'change': 'disappeared', 'endpoint': e} for e in endpoints)]


def observed(result, kind):
    return [o['text'] for o in result.report['observations'] if o['kind'] == kind]


ELSEWHERE = endpoint('subscriber', '/listener', '/other')


def test_orphan_publisher_and_subscriber_of_one_type_are_a_suspected_wrong_remap(run):
    result = run(recording(endpoints=[PUBLISHER, ELSEWHERE]), manifest=None)

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]
    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['topics./chatter.subscribers']
    assert result.out.startswith(
        'Diagnosed: /listener has a wrong remap of /chatter (suspected).\n')
    assert '/talker may be the one with the wrong name' in result.out
    assert 'topics./chatter.subscribers would settle this' in result.out


def test_publisher_is_suspected_of_the_remap_if_several_nodes_want_the_other_topic(run):
    viewer = endpoint('subscriber', '/viewer', '/other')
    result = run(recording(nodes=['/listener', '/talker', '/viewer'],
                           endpoints=[PUBLISHER, ELSEWHERE, viewer]), manifest=None)

    assert causes(result) == [('wrong_remap', '/talker', '/other', 'suspected')]
    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['topics./other.publishers']


def test_several_orphan_publishers_that_fit_are_all_named(run):
    second = endpoint('publisher', '/talker', '/chatter2')
    result = run(recording(endpoints=[PUBLISHER, second, ELSEWHERE]), manifest=None)

    assert causes(result) == [('wrong_remap', '/listener', None, 'suspected')]
    assert '/listener has a wrong remap of /chatter or /chatter2 (suspected)' in result.out


def test_nobody_is_blamed_if_fewer_topics_fit_than_are_missing(run):
    another = endpoint('subscriber', '/listener', '/another')
    result = run(recording(endpoints=[PUBLISHER, ELSEWHERE, another]), manifest=None)

    assert causes(result) == []
    assert result.report['answer']['outcome'] == "I don't know"
    assert len(result.report['answer']['unexplained_violations']) == 2


@pytest.mark.parametrize('publisher', [
    endpoint('publisher', '/talker', type='std_msgs/msg/Int32'),
    # A node that lacks its input, and whose output nobody uses.
    endpoint('publisher', '/listener')], ids=['another type', 'the same node'])
def test_orphan_subscriber_that_no_publisher_fits_is_a_suspected_dead_node(run, publisher):
    result = run(recording(endpoints=[publisher, ELSEWHERE]), manifest=None)

    # Its name is unknown: only its topic is missing.
    assert causes(result) == [('dead_node', None, '/other', 'suspected')]
    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['nodes', 'topics./other.publishers']
    assert result.out.startswith(
        'Diagnosed: the unknown node that should publish /other is a dead node (suspected).\n')


def test_node_that_left_and_whose_topic_is_missed_is_the_suspected_dead_node(run):
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER], topics={},
                           changes=left('/talker', PUBLISHER)), manifest=None)

    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]
    assert result.report['answer']['root_causes'][0]['settled_by'] == ['nodes']
    assert observed(result, 'departure') == [
        '/talker left the ROS graph 5.2 s into the window and was not back at its end']


def test_departure_that_nothing_misses_is_only_an_observation(run):
    result = run(recording(changes=left('/viewer')), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    (seen,) = [o for o in result.report['observations'] if o['kind'] == 'departure']
    assert (seen['node'], seen['label']) == ('/viewer', 'confirmed')
    assert '/viewer left the ROS graph' in result.out


def test_node_that_restarted_is_observed_as_back(run):
    back = [{'t_s': 7.0, 'change': 'appeared', 'node': '/talker'}]
    result = run(recording(changes=left('/talker') + back), manifest=None)

    assert causes(result) == []
    assert observed(result, 'departure') == [
        '/talker left the ROS graph 5.2 s into the window, but was there again at its end']


def test_running_node_that_removed_its_publisher_is_not_called_dead(run):
    change = {'t_s': 5.2, 'change': 'disappeared', 'endpoint': PUBLISHER}
    result = run(recording(endpoints=[SUBSCRIBER], topics={}, changes=[change]), manifest=None)

    assert causes(result) == []
    assert result.report['answer']['outcome'] == "I don't know"
    assert '/talker stopped publishing it during the window, but is still running' in result.out


def test_orphan_publisher_alone_is_only_an_observation(run):
    result = run(recording(endpoints=[PUBLISHER]), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    assert observed(result, 'unused_topic') == [
        'nobody subscribes to /chatter, which /talker publishes']


def test_undiscovered_publisher_means_that_a_topic_is_no_orphan(run):
    result = run(recording(endpoints=[dict(PUBLISHER, node=None), SUBSCRIBER]), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'


@pytest.mark.parametrize('topic', ['/parameter_events', '/tf_static'])
def test_subscriptions_that_come_with_ros_are_not_orphans(run, topic):
    # A TF listener subscribes to both TF topics, even if the system only uses one.
    tf = endpoint('publisher', '/talker', '/tf', type='tf2_msgs/msg/TFMessage')
    result = run(recording(endpoints=[tf, endpoint('subscriber', '/listener', topic)],
                           topics={'/tf': transforms(10, 'object')}), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'


def test_missing_publisher_explains_the_topics_after_it(run):
    onward = endpoint('publisher', '/listener', '/onward', type='std_msgs/msg/Int32',
                      deadline_ns=100_000_000)
    result = run(recording(nodes=['/listener'], endpoints=[SUBSCRIBER, onward], topics={}),
                 manifest=None)

    (cause,) = result.report['answer']['root_causes']
    assert (cause['fault_type'], len(cause['should_recover'])) == ('dead_node', 1)


@pytest.mark.parametrize('blind', [
    dict(topics={'/chatter': dict(heard(10), messages=[])}, rosout=False),
    dict(probe_stopped={'reason': 'it broke', 't_s': 3.0}), dict(nodes=[], endpoints=[])],
    ids=['nothing received', 'probe stopped', 'no nodes'])
def test_system_that_could_not_be_observed_is_not_called_healthy(run, blind):
    result = run(recording(**blind), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert not result.out.startswith('No fault found.')


def test_nothing_received_is_said_first(run):
    result = run(recording(topics={'/chatter': dict(heard(10), messages=[])}, rosout=False),
                 manifest=None)

    assert result.out.startswith("Couldn't check the system: no messages received.")
    assert '--ipc' in result.out


def test_slow_topic_without_a_target_is_only_an_observation(run):
    result = run(recording(topics={'/chatter': heard(2)}), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    assert observed(result, 'rate') == ['/chatter is published at 2.00 Hz']
    assert '/chatter is published at 2.00 Hz' in result.out


@pytest.mark.parametrize('hz, expected', [
    (10, []), (4, [('slow_publisher', '/talker', '/chatter', 'suspected')])])
def test_topic_below_the_rate_of_its_deadline_is_a_suspected_slow_publisher(run, hz, expected):
    # At least one message every 0.1 s.
    promise = endpoint('publisher', '/talker', deadline_ns=100_000_000)
    result = run(recording(endpoints=[promise, SUBSCRIBER], topics={'/chatter': heard(hz)}),
                 manifest=None)

    assert causes(result) == expected
    if expected:
        (cause,) = result.report['answer']['root_causes']
        assert cause['settled_by'] == ['topics./chatter.min_rate_hz']
        assert 'at least 10 Hz, from the deadline of 0.1 s of /talker' in result.out


def with_parameters(parameters, hz=4, **options):
    return {**recording(topics={'/chatter': heard(hz)}, **options), 'parameters': {
        '/listener': {}, '/talker': {
            name: {'value': value, 'description': ''} for name, value in parameters.items()}}}


def test_topic_below_the_rate_parameter_of_its_node_is_a_suspected_slow_publisher(run):
    result = run(with_parameters({'publish_rate': 10.0}), manifest=None)

    assert causes(result) == [('slow_publisher', '/talker', '/chatter', 'suspected')]
    (cause,) = result.report['answer']['root_causes']
    assert cause['settled_by'] == ['topics./chatter.min_rate_hz']
    assert 'at least 8 Hz, from 80% of publish_rate: 10 of /talker' in result.out


@pytest.mark.parametrize('parameters, hz', [
    # A loop that runs a little slower than it is set to is no fault.
    ({'publish_rate': 10.0}, 9.5),
    # These don't say how often the node publishes, or not clearly.
    ({'baud_rate': 115200}, 4), ({'frequency': 2400}, 4),
    ({'publish_rate': '10'}, 4), ({'publish_rate': True}, 4),
    ({'publish_rate': 0.0}, 4), ({'publish_rate': float('nan')}, 4),
    ({'left.fps': 30, 'right.fps': 60}, 4),
])
def test_rate_parameter_that_is_met_or_unclear_blames_nobody(run, parameters, hz):
    result = run(with_parameters(parameters, hz), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'


def test_rate_parameter_is_held_against_the_fastest_topic_of_its_node(run):
    # Such as an arm that sends its joints often, and counts its cycles rarely.
    status = endpoint('publisher', '/talker', '/status')
    system = with_parameters({'publish_rate': 10.0}, endpoints=[PUBLISHER, SUBSCRIBER, status])
    system['topics'] |= {'/chatter': heard(10), '/status': heard(0.2)}

    assert run(system, manifest=None).report['answer']['outcome'] == 'no fault found'


def test_parameters_are_never_used_with_a_manifest(run):
    manifest = 'nodes: [/talker, /listener]'

    with_them = run(with_parameters({'publish_rate': 10.0}), manifest=manifest)
    without = run(recording(topics={'/chatter': heard(4)}), manifest=manifest)

    assert with_them.report['answer'] == without.report['answer']
    assert with_them.report['measurements'] == without.report['measurements']


def test_node_that_did_not_answer_is_an_observation(run):
    system = recording(responding={'/listener': False})
    system['parameters'] = {'/listener': None, '/talker': {}}
    result = run(system, manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    assert observed(result, 'unanswered') == [
        '/listener did not answer a parameter call']


BROADCASTER = endpoint('publisher', '/talker', '/tf', type='tf2_msgs/msg/TFMessage')


@pytest.mark.parametrize('hz, expected', [
    (10, []), (0.2, [('stale_tf', '/talker', None, 'suspected')])])
def test_frame_older_than_the_default_is_suspected_and_its_age_is_a_fact(run, hz, expected):
    result = run(recording(endpoints=[BROADCASTER], topics={'/tf': transforms(hz, 'object')}),
                 manifest=None)

    assert causes(result) == expected
    ages = [o for o in result.report['observations'] if o['kind'] == 'frame_age']
    assert [o['label'] for o in ages] == ['confirmed']
    if expected:
        (cause,) = result.report['answer']['root_causes']
        assert cause['frame'] == 'object'
        assert cause['settled_by'] == ['frames: object (max_age_s)']
        assert ages[0]['text'] == 'object was 5.00 s old at worst'
        assert "at most 1 s old for 90% of the window, which is this tool's default" in result.out


def test_stale_frame_blames_nobody_if_several_nodes_publish_transforms(run):
    other = endpoint('publisher', '/listener', '/tf', type='tf2_msgs/msg/TFMessage')
    result = run(recording(
        endpoints=[BROADCASTER, other],
        topics={'/tf': together(transforms(10, 'arm'), transforms(0.2, 'object', first=900))}),
        manifest=None)

    assert causes(result) == []
    assert result.report['answer']['outcome'] == "I don't know"
    assert 'frames: object (max_age_s, publisher) would settle this' in result.out


def test_static_frame_has_no_age(run):
    static = endpoint('publisher', '/talker', '/tf_static', type='tf2_msgs/msg/TFMessage',
                      durability='transient_local')
    result = run(recording(endpoints=[static], topics={'/tf_static': transforms(
        1, 'camera', end_s=0.5)}), manifest=None)

    assert result.report['answer']['outcome'] == 'no fault found'
    assert observed(result, 'frame_age') == []


# Each fault with a manifest, and without one.
CHATTER_AND_FRAME = """\
nodes: [/talker, /listener]
topics:
  /chatter:
    type: std_msgs/msg/String
    publishers: [/talker]
    subscribers: [/listener]
    min_rate_hz: 5
    reliability: reliable
    durability: volatile
frames: [{child: object, publisher: /talker, max_age_s: 1}]
"""
TF = {'/tf': transforms(10, 'object')}
SAME_FAULT = {
    'QoS mismatch': (
        dict(endpoints=[WEAK_PUBLISHER, SUBSCRIBER, BROADCASTER],
             topics={'/chatter': heard(10), **TF},
             qos_pairs=[pair(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY)]),
        ('qos_mismatch', '/talker', '/chatter', 'confirmed'),
        ('qos_mismatch', ['/talker', '/listener'], '/chatter', 'confirmed')),
    'wrong remap': (
        dict(endpoints=[PUBLISHER, ELSEWHERE, BROADCASTER], topics={'/chatter': heard(10), **TF}),
        ('wrong_remap', '/listener', '/chatter', 'suspected'),
        ('wrong_remap', '/listener', '/chatter', 'suspected')),
    'dead node': (
        dict(nodes=['/listener'], endpoints=[SUBSCRIBER], topics={}),
        ('dead_node', '/talker', None, 'confirmed'),
        ('dead_node', None, '/chatter', 'suspected')),
    'slow publisher': (
        dict(endpoints=[PUBLISHER, SUBSCRIBER, BROADCASTER], topics={'/chatter': heard(2), **TF}),
        ('slow_publisher', '/talker', '/chatter', 'confirmed'), None),
    'stale TF': (
        dict(endpoints=[PUBLISHER, SUBSCRIBER, BROADCASTER],
             topics={'/chatter': heard(10), '/tf': transforms(0.2, 'object')}),
        ('stale_tf', '/talker', None, 'confirmed'),
        ('stale_tf', '/talker', None, 'suspected')),
}


@pytest.mark.parametrize('system, given, none', SAME_FAULT.values(), ids=SAME_FAULT.keys())
def test_same_fault_with_and_without_a_manifest(run, system, given, none):
    system = recording(**system)

    assert causes(run(system, manifest=CHATTER_AND_FRAME)) == [given]
    alone = run(system, manifest=None)
    assert causes(alone) == ([none] if none else [])
    for cause in alone.report['answer']['root_causes']:
        assert cause['settled_by']
        assert all(entry in alone.out for entry in cause['settled_by'])


@pytest.mark.parametrize('parameters', [
    [], {'/stranger': {}}, {'/talker': []}, {'/talker': {'rate': 5}}])
def test_malformed_parameters_give_a_clear_error(run, parameters):
    result = run({**recording(), 'parameters': parameters}, manifest=None)

    assert result.code == 2 and 'not a complete recording' in result.err


@pytest.mark.parametrize('fast', [
    {'/tf': transforms(50, 'object')}, {'/shared': heard(50)}], ids=['frames', 'shared topic'])
def test_rate_parameter_is_not_used_if_it_may_be_about_a_topic_that_cannot_be_judged(run, fast):
    (topic,) = fast
    type_ = 'tf2_msgs/msg/TFMessage' if topic == '/tf' else 'std_msgs/msg/String'
    fast_publisher = endpoint('publisher', '/talker', topic, type=type_)
    others = [endpoint('publisher', '/listener', topic)] if topic == '/shared' else []
    system = with_parameters(
        {'publish_rate': 50.0}, endpoints=[PUBLISHER, SUBSCRIBER, fast_publisher, *others])
    system['topics'] |= {'/chatter': heard(1), **fast}

    assert run(system, manifest=None).report['answer']['outcome'] == 'no fault found'


@pytest.mark.parametrize('change', ['appeared', 'disappeared'])
def test_rate_is_not_judged_if_the_publisher_was_there_for_only_part_of_the_window(run, change):
    promise = endpoint('publisher', '/talker', deadline_ns=100_000_000)
    here = change == 'appeared'
    result = run(recording(
        endpoints=[promise] if here else [], nodes=['/talker'] if here else [],
        topics={'/chatter': heard(10, **({'start_s': 8} if here else {'end_s': 5}))},
        changes=[{'t_s': 5.2, 'change': change, 'endpoint': promise}]), manifest=None)

    assert causes(result) == []
    assert result.report['answer']['unexplained_violations'] == []


def test_tf_listener_without_any_transforms_misses_one_node_not_two(run):
    result = run(recording(endpoints=[
        endpoint('subscriber', '/listener', topic, type='tf2_msgs/msg/TFMessage')
        for topic in ('/tf', '/tf_static')], topics={}), manifest=None)

    assert causes(result) == [('dead_node', None, '/tf', 'suspected')]


def test_frames_of_a_node_that_left_should_recover_with_it(run):
    listener = endpoint('subscriber', '/listener', '/tf', type='tf2_msgs/msg/TFMessage')
    result = run(recording(
        nodes=['/listener'], endpoints=[listener],
        topics={'/tf': transforms(10, 'object', end_s=5)},
        changes=left('/talker', BROADCASTER)), manifest=None)

    assert result.report['answer']['outcome'] == 'diagnosed'
    assert causes(result) == [('dead_node', '/talker', None, 'suspected')]
    assert len(result.report['answer']['root_causes'][0]['should_recover']) == 1


def test_every_ambiguous_remap_of_one_node_is_printed(run):
    number = 'std_msgs/msg/Int32'
    result = run(recording(endpoints=[
        ELSEWHERE, endpoint('subscriber', '/listener', '/count', type=number),
        PUBLISHER, endpoint('publisher', '/talker', '/chatter2'),
        endpoint('publisher', '/talker', '/n1', type=number),
        endpoint('publisher', '/talker', '/n2', type=number)]), manifest=None)

    verdict = result.out.splitlines()[0]
    assert '/chatter or /chatter2' in verdict and '/n1 or /n2' in verdict


def test_node_that_answered_without_giving_its_parameters_is_an_observation(run):
    system = {**recording(), 'parameters': {'/listener': {}, '/talker': None}}

    assert observed(run(system, manifest=None), 'unanswered') == [
        '/talker answered a parameter call, but did not give its parameters in time']
