"""Marks one answer against a scenario's true root causes, as docs/benchmark/scoring.md says."""
from typing import NamedTuple

NODE_ONLY = ('wrong_remap', 'dead_node', 'stale_tf')
NODE_AND_TOPIC = ('qos_mismatch', 'slow_publisher')
FAULT_TYPES = NODE_ONLY + NODE_AND_TOPIC

INCOMPLETE = 'no fault found, but checks incomplete'
WITH_CAUSES = ('diagnosed', 'partly diagnosed')
WITHOUT_CAUSES = ('no fault found', INCOMPLETE, "I don't know", 'no answer')


class Mark(NamedTuple):
    kind: str  # 'correct', or the way in which it isn't
    missed: int
    extra: int
    right_type_only: int  # missed causes whose fault type was named at a wrong location
    right_node_only: int  # missed causes whose node was named with a wrong fault type


def mark(answer, root_causes, *, either_endpoint=False):
    """`either_endpoint` accepts both sides of a QoS mismatch, for the run without a manifest."""
    named = {_scored(c['fault_type'], c['location'], c['topic']) for c in answer['root_causes']}
    true = [_accepted(c, either_endpoint) for c in root_causes]
    missed = [accepted for accepted in true if not accepted & named]
    extra = named - set().union(*true)
    return Mark(
        kind=_kind(answer, root_causes, missed, extra),
        missed=len(missed),
        extra=len(extra),
        right_type_only=sum(
            any(fault == e[0] for fault, _, _ in m for e in extra) for m in missed),
        right_node_only=sum(
            any(node == e[1] and fault != e[0] for fault, node, _ in m for e in extra)
            for m in missed))


def _scored(fault_type, node, topic):
    return fault_type, node, topic if fault_type in NODE_AND_TOPIC else None


def _accepted(cause, either_endpoint):
    """Every answer that names this one true cause."""
    nodes = [cause['location'], *cause.get('also_accept', [])]
    if either_endpoint and cause['fault_type'] == 'qos_mismatch':
        nodes.append(cause['other_endpoint'])
    return {_scored(cause['fault_type'], node, cause.get('topic')) for node in nodes}


def _kind(answer, root_causes, missed, extra):
    outcome = answer['outcome']
    if outcome in ("I don't know", 'no answer'):
        return outcome
    if not missed and not extra:
        return 'correct'
    if not root_causes:
        return 'false alarm'
    return 'wrong diagnosis' if answer['root_causes'] else 'missed fault'
