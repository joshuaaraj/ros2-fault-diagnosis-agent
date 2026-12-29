"""
What to expect of a system that has no manifest, from the recording alone.

The result has the form of a parsed manifest, but `given` is false: nobody stated this as the
intent, so whatever departs from it is only suspected.
"""
import math

from fault_diagnosis.blind_spots import seen_endpoints
from fault_diagnosis.dataflow import ROS_TOPICS, TF_TOPICS
from fault_diagnosis.frames import heard_frames
from fault_diagnosis.rates import measure_rates, publishers

# A deadline that nobody set is recorded as the longest possible time, about 292 years.
NO_DEADLINE_NS = 2**63 - 1

# Above this age, a moving frame is suspected to be too old.
DEFAULT_MAX_AGE_S = 1.0

# Parameters that say how often their node publishes, by the last part of their name. Many others
# only sound like it, such as `baud_rate`, `sample_rate` and a controller's `update_rate`.
RATE_PARAMETERS = {
    'publish_rate', 'publish_rate_hz', 'publish_frequency', 'publish_hz', 'publishing_rate',
    'publishing_frequency', 'pub_rate', 'pub_frequency', 'frame_rate', 'framerate', 'fps',
    'rate', 'rate_hz', 'frequency', 'frequency_hz',
}
# A parameter states the intended rate, not a minimum, and a healthy loop can run a little slower.
RATE_SHARE = 0.8


def expect(recording):
    return {
        'given': False,
        'nodes': [],
        'topics': _rate_targets(recording),
        # A frame on /tf_static has no age.
        'frames': [{'child': child, 'max_age_s': DEFAULT_MAX_AGE_S}
                   for child, topics in sorted(heard_frames(recording).items())
                   if '/tf' in topics],
    }


def _rate_targets(recording):
    """Return the topics whose rate the system itself states a target for."""
    return {**_parameter_targets(recording), **_deadline_targets(recording)}


def _parameter_targets(recording):
    """
    Return a minimum rate for the fastest topic of each node with one rate parameter.

    A parameter doesn't say which topic it is about. If the fastest one is too slow, all are.
    """
    rates = measure_rates(recording)
    targets = {}
    for node, parameters in sorted((recording.get('parameters') or {}).items()):
        stated = {name: p['value'] for name, p in (parameters or {}).items()
                  if name.rpartition('.')[2] in RATE_PARAMETERS and _is_rate(p['value'])}
        topics = [t for t in rates if _publishes_steadily(node, t, recording)]
        if len(stated) != 1 or not topics:
            continue
        ((name, value),) = stated.items()
        # A topic whose rate is unknown could be the one that is fast enough.
        fastest = max(topics, key=lambda t: (
            math.inf if rates[t]['rate_hz'] is None else rates[t]['rate_hz']))
        targets[fastest] = {
            'min_rate_hz': RATE_SHARE * value,
            'source': f'{RATE_SHARE:.0%} of {name}: {value:g} of {node}'}
    return targets


def _is_rate(value):
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and 0 < value < math.inf)


def _publishes_steadily(node, topic, recording):
    """Whether a node alone publishes a topic, and not only for late subscribers, or frames."""
    users = publishers(recording, topic).values()
    return (topic not in ROS_TOPICS and topic not in TF_TOPICS
            and {e['node'] for e in users} == {node}
            and all(e['qos']['durability'] != 'transient_local' for e in users))


def _deadline_targets(recording):
    """
    Return a minimum rate for each published topic with a deadline.

    That of a publisher is its own promise, so a subscriber's only counts without one.
    """
    deadlines = {}
    for e in seen_endpoints(recording):
        deadline_ns = e['qos'].get('deadline_ns', NO_DEADLINE_NS)
        if 0 < deadline_ns < NO_DEADLINE_NS:
            deadlines.setdefault(e['topic'], {}).setdefault(e['kind'], []).append(
                (deadline_ns, e['node']))
    targets = {}
    for topic, by_kind in sorted(deadlines.items()):
        deadline_ns, node = min(by_kind.get('publisher') or by_kind['subscriber'],
                                key=lambda found: (found[0], found[1] or ''))
        targets[topic] = {
            'min_rate_hz': 1e9 / deadline_ns,
            'source': f'the deadline of {deadline_ns / 1e9:g} s '
                      f'of {node or "an undiscovered node"}'}
    return targets
