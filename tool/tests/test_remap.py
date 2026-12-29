"""Wrong remaps: a listed node uses another topic name, or runs under another node's name."""
from conftest import (
    MANIFEST, PUBLISHER, RELIABILITY, SUBSCRIBER, causes, endpoint, pair, recording)

LOST = endpoint('subscriber', '/listener', '/chatter_raw')
UNTYPED = MANIFEST.replace('    type: std_msgs/msg/String\n', '')


def test_node_on_a_wrong_topic_name_is_a_wrong_remap_and_not_a_dead_node(run):
    result = run(recording(endpoints=[PUBLISHER, LOST]))

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]
    assert result.out == """\
Diagnosed: /listener has a wrong remap of /chatter (suspected).
Blamed by: the rules
What to do: find where /listener gets the wrong name; it could be a remap or the code, \
and this evidence can't tell which.

Evidence
  M4 (confirmed): /listener does not subscribe to /chatter, but subscribes to /chatter_raw
     measured: absent, expected: present
     manifest: topics./chatter.subscribers: /listener

Not in the manifest, and not a fault: topics /chatter_raw

Checks: 1 failed, 4 passed
"""


def test_publisher_on_a_wrong_topic_name_is_found_too(run):
    result = run(recording(
        endpoints=[endpoint('publisher', '/talker', '/chatter_raw'), SUBSCRIBER]))

    assert causes(result) == [('wrong_remap', '/talker', '/chatter', 'suspected')]
    assert '/talker does not publish /chatter, but publishes /chatter_raw' in result.out


def test_debug_topic_beside_a_missing_publisher_is_only_a_suspected_remap(run):
    # /talker always publishes this topic, and lacks /chatter for another reason. A real remap
    # would give the same recording.
    debug = endpoint('publisher', '/talker', '/chatter_debug')
    result = run(recording(endpoints=[debug, SUBSCRIBER]))

    assert causes(result) == [('wrong_remap', '/talker', '/chatter', 'suspected')]
    assert result.out.startswith(
        'Diagnosed: /talker has a wrong remap of /chatter (suspected).')
    # That the publisher is absent is visible, whatever the reason.
    assert '(confirmed): /talker does not publish /chatter, but publishes /chatter_debug' in result.out


def test_wrong_remap_is_found_even_if_the_manifest_gives_no_type(run):
    result = run(recording(endpoints=[PUBLISHER, LOST]), manifest=UNTYPED)

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]
    assert result.out.startswith(
        'Diagnosed: /listener has a wrong remap of /chatter (suspected).')


def test_wrong_remap_names_every_topic_that_could_be_the_wrong_one(run):
    other = endpoint('subscriber', '/listener', '/chatter_old')
    result = run(recording(endpoints=[PUBLISHER, other, LOST]))

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]
    assert 'does not subscribe to /chatter, but subscribes to /chatter_old and /chatter_raw' in result.out


def test_wrong_remap_is_found_even_if_an_endpoints_node_is_unknown(run):
    result = run(recording(endpoints=[PUBLISHER, LOST, dict(SUBSCRIBER, node=None)]))

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]


def test_topic_that_cannot_be_the_missing_one_is_no_evidence_of_a_remap(run):
    of_another_type = endpoint('subscriber', '/listener', '/image', type='sensor_msgs/msg/Image')
    of_every_node = endpoint('subscriber', '/listener', '/parameter_events')
    of_another_node = endpoint('subscriber', '/extra', '/chatter_raw')
    result = run(recording(
        endpoints=[PUBLISHER, of_another_type, of_every_node, of_another_node]))

    assert causes(result) == []
    assert result.report['answer']['unexplained_violations'] == ['M4']


def test_topic_that_the_node_is_meant_to_use_is_no_evidence_of_a_remap(run):
    manifest = 'topics: {/a: {subscribers: [/listener]}, /b: {subscribers: [/listener]}}'
    result = run(recording(endpoints=[endpoint('subscriber', '/listener', '/a')]),
                 manifest=manifest)

    assert causes(result) == []


def test_one_wrong_topic_does_not_account_for_two_missing_ones(run):
    manifest = 'topics: {/a: {subscribers: [/listener]}, /b: {subscribers: [/listener]}}'
    result = run(recording(endpoints=[LOST]), manifest=manifest)

    assert causes(result) == []
    assert result.report['answer']['unexplained_violations'] == ['M1', 'M2']


def test_qos_mismatch_on_the_wrong_topic_should_recover_with_the_remap(run):
    other = endpoint('publisher', '/talker', '/chatter_raw', reliability='best_effort')
    result = run(recording(endpoints=[PUBLISHER, other, LOST],
                           qos_pairs=[pair(other, LOST, RELIABILITY)]))

    (cause,) = result.report['answer']['root_causes']
    assert cause['fault_type'] == 'wrong_remap' and cause['should_recover'] == ['M5']
    assert result.report['answer']['outcome'] == 'diagnosed'


def test_qos_mismatch_is_kept_if_several_topics_could_be_the_wrong_one(run):
    old = endpoint('subscriber', '/listener', '/chatter_old')
    other = endpoint('publisher', '/talker', '/chatter_raw', reliability='best_effort')
    result = run(recording(endpoints=[PUBLISHER, other, old, LOST],
                           qos_pairs=[pair(other, LOST, RELIABILITY)]))

    assert causes(result) == [('wrong_remap', '/listener', '/chatter', 'suspected')]
    assert result.report['answer']['unexplained_violations'] == ['M5']


def test_wrong_remap_onto_a_topic_the_node_already_uses_is_found(run):
    manifest = '''\
topics:
  /left: {type: std_msgs/msg/String, subscribers: [/listener]}
  /right: {type: std_msgs/msg/String, subscribers: [/listener]}
'''
    right = endpoint('subscriber', '/listener', '/right')
    result = run(recording(endpoints=[right, dict(right, gid='ff')]), manifest=manifest)

    assert causes(result) == [('wrong_remap', '/listener', '/left', 'suspected')]
    assert '/listener does not subscribe to /left, but subscribes to /right' in result.out


def test_absent_node_running_under_another_listed_name_is_a_wrong_remap(run):
    result = run(recording(
        nodes=['/listener', '/listener'],
        endpoints=[endpoint('publisher', '/listener'), SUBSCRIBER]))

    assert causes(result) == [('wrong_remap', '/talker', None, 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert result.out.startswith('Diagnosed: /talker is running under a wrong name.')
    assert '/talker is running under the name /listener' in result.out


def test_absent_node_that_took_the_place_of_another_listed_node_is_a_wrong_remap(run):
    result = run(recording(nodes=['/listener'], endpoints=[endpoint('publisher', '/listener')]))

    assert causes(result) == [('wrong_remap', '/talker', None, 'confirmed')]
    # What became of the real /listener is not known.
    assert result.report['answer']['unexplained_violations'] == ['M4']


def test_endpoints_of_a_renamed_node_are_not_blamed_on_the_owner_of_the_name(run):
    manifest = '''\
nodes: [/a, /b]
topics:
  /from_a: {type: std_msgs/msg/String, publishers: [/a]}
  /from_b: {type: std_msgs/msg/String, publishers: [/b]}
'''
    result = run(recording(nodes=['/b'], endpoints=[endpoint('publisher', '/b', '/from_a')]),
                 manifest=manifest)

    assert causes(result) == [('wrong_remap', '/a', None, 'confirmed')]


def test_listed_node_that_also_has_the_absent_nodes_endpoints_is_not_that_node(run):
    result = run(recording(
        nodes=['/listener'], endpoints=[endpoint('publisher', '/listener'), SUBSCRIBER]))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]


def test_second_node_without_the_absent_nodes_endpoints_does_not_stand_in_for_it(run):
    result = run(recording(nodes=['/listener', '/listener'], endpoints=[SUBSCRIBER]))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]


def test_second_copy_of_a_node_is_not_an_absent_node_that_shares_its_topics(run):
    manifest = """\
nodes: [/a, /b]
topics: {/chatter: {subscribers: [/a, /b]}}
"""
    result = run(recording(nodes=['/b', '/b'], endpoints=[
        endpoint('subscriber', '/b'), dict(endpoint('subscriber', '/b'), gid='ff')]),
        manifest=manifest)

    assert causes(result) == [('dead_node', '/a', None, 'confirmed')]


def test_unlisted_node_is_not_used_as_evidence_that_an_absent_node_was_renamed(run):
    result = run(recording(
        nodes=['/listener', '/talker_2'],
        endpoints=[endpoint('publisher', '/talker_2'), SUBSCRIBER]))

    assert causes(result) == [('dead_node', '/talker', None, 'confirmed')]
    assert result.report['notes']['unlisted_nodes'] == ['/talker_2']


def test_type_that_differs_from_the_manifest_is_noted_but_is_no_fault(run):
    result = run(recording(endpoints=[
        dict(PUBLISHER, type='std_msgs/msg/Header'), SUBSCRIBER]))

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.report['notes']['type_differences'] == [{
        'topic': '/chatter', 'expected': 'std_msgs/msg/String', 'found': 'std_msgs/msg/Header',
        'nodes': ['/talker']}]
    assert ('Type differs from the manifest, and not a fault: /chatter is std_msgs/msg/Header, '
            'not std_msgs/msg/String, at /talker') in result.out
