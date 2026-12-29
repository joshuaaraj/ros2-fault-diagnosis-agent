"""
What the tool saw of a system without a manifest that is worth knowing, but proves no fault.

An observation is a fact, so it is confirmed, but it is no violation and names no cause.
"""
from fault_diagnosis.dataflow import ROS_TOPICS
from fault_diagnosis.orphans import unused_topics
from fault_diagnosis.rates import publishers, rate_reason


def observe(recording, rates, measurements):
    """`rates` are those of `measure_rates`."""
    return [
        *_departures(recording),
        *_unanswered(recording),
        *_unused_topics(recording),
        *_rates(recording, rates),
        *_frame_ages(measurements),
    ]


def _observation(kind, text, *, node=None, topic=None):
    return {'kind': kind, 'node': node, 'topic': topic, 'label': 'confirmed', 'text': text}


def _departures(recording):
    last = {c['node']: c['t_s'] for c in recording['changes']
            if 'node' in c and c['change'] == 'disappeared'}
    return [
        _observation('departure', f'{node} left the ROS graph {t_s:.1f} s into the window'
                     + (', but was there again at its end' if node in recording['nodes']
                        else ' and was not back at its end'), node=node)
        for node, t_s in last.items()]


def _unanswered(recording):
    return [
        _observation('unanswered', f'{node} did not answer a parameter call; it may have hung, '
                     'be busy or never spin', node=node)
        for node, answered in sorted(recording['responding'].items()) if answered is False]


def _unused_topics(recording):
    found = []
    for topic, endpoints in unused_topics(recording).items():
        nodes = sorted({e['node'] or 'an undiscovered node' for e in endpoints})
        found.append(_observation(
            'unused_topic', f'nobody subscribes to {topic}, which {" and ".join(nodes)} '
            f'{"publishes" if len(nodes) == 1 else "publish"}', topic=topic))
    return found


def _rates(recording, rates):
    found = []
    for topic, rate in rates.items():
        users = publishers(recording, topic).values()
        # What is stored for late subscribers is usually sent once, so its rate says nothing.
        if topic in ROS_TOPICS or not users or any(
                e['qos']['durability'] == 'transient_local' for e in users):
            continue
        found.append(_observation('rate', rate_reason(rate), topic=topic))
    return found


def _frame_ages(measurements):
    """Return the worst age of each frame. Fresh ones from one publisher share an observation."""
    groups = {}
    for m in measurements:
        if m['check'] == 'max_age' and m['status'] != 'not_run':
            fresh = m['status'] == 'passed'
            age = None if fresh else f'{m["worst_age_s"]:.2f}'
            groups.setdefault((m['node'], m['topic'], age), []).append(m)
    found = []
    for (node, topic, age), group in groups.items():
        text = f'{", ".join(m["frame"] for m in group)} {"was" if len(group) == 1 else "were"} '
        if age is None:
            text += f'never older than {max(m["worst_age_s"] for m in group):.2f} s'
        else:
            text += f'{age} s old at worst'
        found.append(_observation('frame_age', text, node=node, topic=topic))
    return found
