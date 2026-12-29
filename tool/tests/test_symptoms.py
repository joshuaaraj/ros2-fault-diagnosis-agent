"""Cause or symptom: a violation downstream of another one is not a cause of its own."""
import pytest

from conftest import RELIABILITY, causes, endpoint, heard, pair, recording

# /source -> /a -> /filter -> /b -> /sink, and /other -> /c on its own.
MANIFEST = """\
nodes: [/source, /filter, /sink, /other]
topics:
  /a: {publishers: [/source], subscribers: [/filter], min_rate_hz: 25, reliability: best_effort}
  /b: {publishers: [/filter], subscribers: [/sink], min_rate_hz: 20}
  /c: {publishers: [/other], min_rate_hz: 20}
"""
A = endpoint('publisher', '/source', '/a', reliability='best_effort')
FILTER = endpoint('subscriber', '/filter', '/a', reliability='best_effort')
B = endpoint('publisher', '/filter', '/b')
SINK = endpoint('subscriber', '/sink', '/b')
C = endpoint('publisher', '/other', '/c')
NODES = ['/filter', '/other', '/sink', '/source']


def chain(a=30, b=30, c=30, nodes=NODES, endpoints=(A, FILTER, B, SINK, C), **options):
    return recording(
        nodes=nodes, endpoints=endpoints,
        topics={'/a': heard(a), '/b': heard(b), '/c': heard(c)}, **options)


@pytest.fixture
def run(run):
    def run_chain(recording, manifest=MANIFEST):
        return run(recording, manifest)
    return run_chain


def symptoms(result):
    """Return the reason for every dismissed rate, by topic."""
    found = {m['id']: m for m in result.report['measurements']}
    return {found[d['measurement']]['topic']: d['reason']
            for d in result.report['rules_answer']['dismissed_symptoms']
            if found[d['measurement']]['check'] == 'min_rate'}


def test_slow_topic_downstream_of_a_slow_publisher_is_a_symptom(run):
    result = run(chain(a=10, b=10))

    assert causes(result) == [('slow_publisher', '/source', '/a', 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    (reason,) = symptoms(result).values()
    assert reason.endswith('/a -> /filter -> /b')
    symptom = result.out.split('Should recover once this is fixed')[1]
    assert '/b is published at 10.00 Hz' in symptom


def test_slow_publisher_behind_healthy_input_is_the_cause(run):
    result = run(chain(b=10))

    assert causes(result) == [('slow_publisher', '/filter', '/b', 'confirmed')]


def test_slow_publisher_is_only_suspected_if_its_input_was_not_checked(run):
    result = run(chain(b=10), manifest=MANIFEST.replace(
        'subscribers: [/filter], min_rate_hz: 25, ', 'subscribers: [/filter], '))

    assert causes(result) == [('slow_publisher', '/filter', '/b', 'suspected')]


def test_everything_that_a_dead_node_silenced_is_a_symptom(run):
    result = run(chain(a=0, b=0, nodes=NODES[:3], endpoints=(FILTER, B, SINK, C)))

    assert causes(result) == [('dead_node', '/source', None, 'confirmed')]
    assert result.report['answer']['outcome'] == 'diagnosed'
    assert symptoms(result).keys() == {'/a', '/b'}


def test_topic_silenced_by_a_qos_mismatch_is_a_symptom(run):
    greedy = endpoint('subscriber', '/filter', '/a')
    result = run(chain(b=0, endpoints=(A, greedy, B, SINK, C),
                       qos_pairs=[pair(A, greedy, RELIABILITY)]))

    assert causes(result) == [('qos_mismatch', '/filter', '/a', 'confirmed')]
    assert symptoms(result).keys() == {'/b'}


def test_topics_silenced_by_a_wrong_remap_are_symptoms(run):
    for wrong in (FILTER, A):
        moved = dict(wrong, topic='/raw')
        endpoints = [moved if e is wrong else e for e in (A, FILTER, B, SINK, C)]
        manifest = MANIFEST.replace(
            '/a: {', '/a: {type: std_msgs/msg/String, ')
        result = run(chain(a=30 if wrong is FILTER else 0, b=0, endpoints=endpoints),
                     manifest=manifest)

        assert causes(result) == [('wrong_remap', wrong['node'], '/a', 'confirmed')]
        assert result.report['answer']['outcome'] == 'diagnosed'


def test_faults_on_separate_branches_are_separate_causes(run):
    result = run(chain(a=10, b=10, c=5))

    assert causes(result) == [
        ('slow_publisher', '/source', '/a', 'confirmed'),
        ('slow_publisher', '/other', '/c', 'confirmed')]
    assert symptoms(result).keys() == {'/b'}


def test_dead_node_beside_a_slow_publisher_on_another_branch(run):
    result = run(chain(a=0, b=0, c=5, nodes=NODES[:3], endpoints=(FILTER, B, SINK, C)))

    assert causes(result) == [
        ('dead_node', '/source', None, 'confirmed'),
        ('slow_publisher', '/other', '/c', 'confirmed')]
    first, second = result.report['answer']['root_causes']
    assert len(first['should_recover']) == 3 and second['should_recover'] == []


def test_links_that_the_manifest_leaves_out_come_from_the_live_graph(run):
    # /source -> /a -> /relay -> /hidden -> /other -> /c, of which the manifest lists only ends.
    live = [endpoint('subscriber', '/relay', '/a', reliability='best_effort'),
            endpoint('publisher', '/relay', '/hidden'),
            endpoint('subscriber', '/other', '/hidden')]
    manifest = MANIFEST.replace(' subscribers: [/filter],', '')
    result = run(chain(a=10, b=30, c=10, endpoints=(A, FILTER, B, SINK, C, *live)),
                 manifest=manifest)

    assert causes(result) == [('slow_publisher', '/source', '/a', 'confirmed')]
    assert symptoms(result)['/c'].endswith('/a -> /relay -> /hidden -> /other -> /c')


def test_topics_that_every_node_has_link_nothing(run):
    shared = [endpoint(kind, node, topic) for kind in ('publisher', 'subscriber')
              for node in NODES for topic in ('/rosout', '/parameter_events')]
    result = run(chain(a=10, c=5, endpoints=(A, FILTER, B, SINK, C, *shared)))

    assert len(causes(result)) == 2


def test_symptom_of_an_unexplained_violation_is_shown_with_its_reason(run):
    result = run(chain(a=0, b=0, endpoints=(FILTER, B, SINK, C)))

    assert result.report['answer']['outcome'] == "I don't know"
    assert len(result.report['answer']['unexplained_violations']) == 1
    assert symptoms(result).keys() == {'/a', '/b'}
    assert 'Symptoms of the unexplained' in result.out


LOOP = """\
nodes: [/x, /y]
topics:
  /to_y: {publishers: [/x], subscribers: [/y], min_rate_hz: 20}
  /to_x: {publishers: [/y], subscribers: [/x], min_rate_hz: 20}
"""


def loop(to_y, to_x):
    return recording(
        nodes=['/x', '/y'],
        endpoints=[endpoint('publisher', '/x', '/to_y'), endpoint('subscriber', '/y', '/to_y'),
                   endpoint('publisher', '/y', '/to_x'), endpoint('subscriber', '/x', '/to_x')],
        topics={'/to_y': heard(to_y), '/to_x': heard(to_x)})


def test_two_slow_topics_in_a_loop_blame_nobody(run):
    result = run(loop(10, 10), manifest=LOOP)

    # Either could have slowed the other.
    assert result.report['answer']['outcome'] == "I don't know"
    assert len(result.report['answer']['unexplained_violations']) == 2


def test_one_slow_topic_in_a_loop_is_the_cause(run):
    result = run(loop(10, 30), manifest=LOOP)

    assert causes(result) == [('slow_publisher', '/x', '/to_y', 'confirmed')]


def test_live_links_add_to_the_ones_in_the_manifest(run):
    # The manifest lists other subscribers of /a, but not /other.
    result = run(chain(a=10, b=30, c=10, endpoints=(
        A, FILTER, B, SINK, C, endpoint('subscriber', '/other', '/a', reliability='best_effort'))))

    assert causes(result) == [('slow_publisher', '/source', '/a', 'confirmed')]
    assert symptoms(result).keys() == {'/c'}


def test_topic_silenced_by_a_symptom_should_recover_with_its_cause(run):
    # /source publishes on /raw by mistake, where its QoS doesn't suit /other.
    raw = endpoint('publisher', '/source', '/raw', reliability='best_effort')
    greedy = endpoint('subscriber', '/other', '/raw')
    result = run(
        chain(a=0, b=0, c=0, endpoints=(raw, FILTER, B, SINK, C, greedy),
              qos_pairs=[pair(raw, greedy, RELIABILITY)]),
        manifest=MANIFEST.replace('/a: {', '/a: {type: std_msgs/msg/String, '))

    (cause,) = result.report['answer']['root_causes']
    dismissed = [d['measurement'] for d in result.report['rules_answer']['dismissed_symptoms']]
    assert cause['fault_type'] == 'wrong_remap'
    assert sorted(cause['should_recover']) == sorted(dismissed)
    assert '/c is silent' in result.out
