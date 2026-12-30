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
    """`either_endpoint` accepts either side of a QoS mismatch, or one cause naming both, for the
    run without a manifest."""
    same_node = {(c['fault_type'], other): c['location']
                 for c in root_causes for other in c.get('also_accept', [])}
    extra = {_scored(c, same_node) for c in answer['root_causes']}
    missed = []
    for cause in root_causes:
        # One named cause at most accounts for a true one. Any other is extra.
        found = next((a for a in _accepted(cause, either_endpoint) if a in extra), None)
        if found:
            extra.remove(found)
        else:
            missed.append(_scored(cause))
    return Mark(
        kind=_kind(answer, root_causes, missed, extra),
        missed=len(missed),
        extra=len(extra),
        right_type_only=sum(any(m.fault_type == e.fault_type for e in extra) for m in missed),
        right_node_only=sum(
            any(m.nodes & e.nodes and m.fault_type != e.fault_type for e in extra)
            for m in missed))


class _Scored(NamedTuple):
    """The fields of a cause that are scored. Causes that agree on them are one cause."""
    fault_type: str
    nodes: frozenset  # one node, both endpoints of a QoS mismatch, or none if it has no name
    topic: str


def _scored(cause, same_node=None):
    fault_type, location = cause['fault_type'], cause['location']
    nodes = [location] if isinstance(location, str) else location or []
    return _Scored(
        fault_type,
        frozenset((same_node or {}).get((fault_type, node), node) for node in nodes),
        cause.get('topic') if fault_type in NODE_AND_TOPIC else None)


def _accepted(cause, either_endpoint):
    """Every answer that names this one true cause."""
    scored = _scored(cause)
    if not (either_endpoint and cause['fault_type'] == 'qos_mismatch'):
        return [scored]
    other = frozenset([cause['other_endpoint']])
    return [scored._replace(nodes=nodes) for nodes in (scored.nodes, other, scored.nodes | other)]


def _kind(answer, root_causes, missed, extra):
    outcome = answer['outcome']
    if outcome in ("I don't know", 'no answer'):
        return outcome
    if not missed and not extra:
        return 'correct'
    if not root_causes:
        return 'false alarm'
    return 'wrong diagnosis' if answer['root_causes'] else 'missed fault'
