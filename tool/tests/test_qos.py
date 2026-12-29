"""QoS mismatches: ROS says which pairs are incompatible, the manifest says which side is wrong."""
import pytest

from conftest import (
    DEADLINE, DURABILITY, MANIFEST, PUBLISHER, RELIABILITY, SUBSCRIBER, causes, endpoint, pair,
    recording)

BEST_EFFORT = MANIFEST.replace('reliability: reliable', 'reliability: best_effort')
WEAK_PUBLISHER = endpoint('publisher', '/talker', reliability='best_effort')


def mismatch(publisher, subscriber, reason, **options):
    return recording(
        endpoints=[publisher, subscriber], qos_pairs=[pair(publisher, subscriber, reason)],
        **options)


def test_subscriber_that_asks_for_more_than_the_manifest_is_blamed(run):
    result = run(mismatch(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY), manifest=BEST_EFFORT)

    assert causes(result) == [('qos_mismatch', '/listener', '/chatter', 'confirmed')]
    assert result.out == """\
Diagnosed: /listener has a QoS mismatch on /chatter.
Blamed by: the rules
What to do: change the reliability of /listener on /chatter to best_effort.

Evidence
  M5 (confirmed): /talker offers best_effort on /chatter but /listener asks for reliable, \
so no data passes between them
     measured: incompatible, expected: compatible
     manifest: topics./chatter.reliability: best_effort

Checks: 1 failed, 5 passed
"""


def test_publisher_that_offers_less_than_the_manifest_is_blamed(run):
    result = run(mismatch(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY))

    assert causes(result) == [('qos_mismatch', '/talker', '/chatter', 'confirmed')]
    assert 'change the reliability of /talker on /chatter to reliable' in result.out


@pytest.mark.parametrize('intended, blamed', [
    ('volatile', '/listener'), ('transient_local', '/talker')])
def test_durability_mismatch_is_found_the_same_way(run, intended, blamed):
    result = run(
        mismatch(PUBLISHER, endpoint('subscriber', '/listener', durability='transient_local'),
                 DURABILITY),
        manifest=MANIFEST.replace('durability: volatile', f'durability: {intended}'))

    assert causes(result) == [('qos_mismatch', blamed, '/chatter', 'confirmed')]
    assert f'manifest: topics./chatter.durability: {intended}' in result.out


def test_two_wrong_settings_on_one_side_are_one_cause(run):
    greedy = endpoint('subscriber', '/listener', durability='transient_local')
    result = run(mismatch(WEAK_PUBLISHER, greedy, RELIABILITY + DURABILITY), manifest=BEST_EFFORT)

    (cause,) = result.report['answer']['root_causes']
    assert cause['location'] == '/listener' and len(cause['evidence']) == 2
    assert ('change the reliability of /listener on /chatter to best_effort, '
            'and its durability to volatile.') in result.out


def test_each_side_can_have_its_own_wrong_setting(run):
    greedy = endpoint('subscriber', '/listener', durability='transient_local')
    result = run(mismatch(WEAK_PUBLISHER, greedy, RELIABILITY + DURABILITY))

    assert causes(result) == [
        ('qos_mismatch', '/talker', '/chatter', 'confirmed'),
        ('qos_mismatch', '/listener', '/chatter', 'confirmed')]


def test_compatible_difference_from_the_manifest_is_no_fault(run):
    modest = endpoint('subscriber', '/listener', reliability='best_effort')
    generous = endpoint('publisher', '/talker', durability='transient_local')
    result = run(recording(endpoints=[generous, modest], qos_pairs=[pair(generous, modest)]))

    assert result.report['answer']['outcome'] == 'no fault found'
    assert result.out.endswith('Checks: 0 failed, 6 passed\n')


def test_both_sides_are_named_if_the_manifest_does_not_say_which_is_wrong(run):
    result = run(mismatch(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY),
                 manifest='nodes: [/talker, /listener]')

    assert causes(result) == [('qos_mismatch', ['/talker', '/listener'], '/chatter', 'confirmed')]
    assert result.report['answer']['unexplained_violations'] == []
    assert 'manifest: does not say which side is wrong' in result.out


def test_incompatible_deadline_alone_names_both_sides_as_a_manifest_cannot_state_one(run):
    result = run(mismatch(PUBLISHER, SUBSCRIBER, DEADLINE))

    assert causes(result) == [('qos_mismatch', ['/talker', '/listener'], '/chatter', 'confirmed')]


def test_incompatibility_beyond_reliability_and_durability_is_left_unexplained(run):
    result = run(mismatch(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY + DEADLINE))

    assert result.report['answer']['outcome'] == 'partly diagnosed'
    assert causes(result) == [('qos_mismatch', '/talker', '/chatter', 'confirmed')]
    assert 'Subscription has a deadline, but publisher does not' in result.out


def test_unlisted_node_is_not_used_to_blame_anyone(run):
    viewer = endpoint('subscriber', '/viewer')
    result = run(recording(
        nodes=['/listener', '/talker', '/viewer'],
        endpoints=[WEAK_PUBLISHER, endpoint('subscriber', '/listener', reliability='best_effort'),
                   viewer],
        qos_pairs=[pair(WEAK_PUBLISHER, viewer, RELIABILITY)]), manifest=BEST_EFFORT)

    assert causes(result) == []
    assert result.report['answer']['unexplained_violations'] == ['M5']


def test_other_pairs_broken_by_the_blamed_side_should_recover_with_it(run):
    extra = endpoint('publisher', '/extra', reliability='best_effort')
    result = run(recording(
        endpoints=[WEAK_PUBLISHER, extra, SUBSCRIBER],
        qos_pairs=[pair(WEAK_PUBLISHER, SUBSCRIBER, RELIABILITY),
                   pair(extra, SUBSCRIBER, RELIABILITY)]), manifest=BEST_EFFORT)

    (cause,) = result.report['answer']['root_causes']
    assert (cause['evidence'], cause['should_recover']) == (['M5'], ['M6'])
    assert result.report['answer']['outcome'] == 'diagnosed'


def test_pair_that_ros_cannot_judge_is_neither_passed_nor_failed(run):
    result = run(recording(qos_pairs=[
        pair(PUBLISHER, SUBSCRIBER, 'WARNING: Reliable subscription, but publisher is unknown;',
             'warning')]))

    assert result.report['answer']['outcome'] == 'no fault found, but checks incomplete'
    assert ('M5: ROS says of /talker and /listener on /chatter: WARNING: Reliable subscription, '
            'but publisher is unknown') in result.out
    assert result.out.endswith('Checks: 0 failed, 5 passed, 1 not run\n')
