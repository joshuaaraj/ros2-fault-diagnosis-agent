"""
Whether a trial has the change that its scenario injects. Separate from the tool's rules, and never
about symptoms: dropping trials with unusual ones would select convenient trials.
"""
from statistics import median

from harness.lab import TrialFailure


def check_trial(observed, expected_processes, checks):
    """Raise TrialFailure if a trial must be discarded. `checks` come from the scenario's file."""
    dead = expected_processes - observed.processes
    if dead:
        raise TrialFailure(f'not running after the recording: {", ".join(sorted(dead))}')
    recorded = observed.read()
    for check in checks:
        (name, value), = check.items()
        failure = CHECKS[name](recorded, value)
        if failure:
            raise TrialFailure(f'recording check: {failure}')


def _node_absent(recorded, node):
    if not recorded['nodes']:
        return f'it shows no nodes at all, so the absence of {node} proves nothing'
    if node in recorded['nodes']:
        return f'{node} is still there'
    return None


def _node_present(recorded, node):
    return None if node in recorded['nodes'] else f'{node} is not there'


def _publishes(recorded, expected):
    if _endpoints(recorded, 'publisher', **expected):
        return None
    return f'{expected["node"]} does not publish {expected["topic"]}'


def _subscribes(recorded, expected):
    """A subscription to one topic instead of another."""
    node, topic, other = expected['node'], expected['topic'], expected['instead_of']
    if not _endpoints(recorded, 'subscriber', node, topic):
        return f'{node} does not subscribe to {topic}'
    if _endpoints(recorded, 'subscriber', node, other):
        return f'{node} still subscribes to {other}'
    return None


def _subscriber_qos(recorded, expected):
    node, topic, policies = expected['node'], expected['topic'], expected['qos']
    found = _endpoints(recorded, 'subscriber', node, topic)
    if not found:
        return f'{node} does not subscribe to {topic}'
    for policy, value in policies.items():
        actual = {e['qos'][policy] for e in found}
        if actual != {value}:
            return (f'{node} subscribes to {topic} with {policy} {", ".join(sorted(actual))}, '
                    f'not {value}')
    return None


def _rate(recorded, expected):
    """
    How often a topic is usually sent.

    From the median interval, so that a trial isn't discarded because the publisher stalled for a
    while: that is not part of the injection, but may be what makes a diagnosis hard.
    """
    topic, hz = expected['topic'], expected['hz']
    sent = sorted((sent_ns, number) for _, sent_ns, number, _ in _messages(recorded, topic)
                  if number is not None)
    # The numbers also count what the recorder missed.
    intervals = [(next_ns - ns) / (next_number - number)
                 for (ns, number), (next_ns, next_number) in zip(sent, sent[1:])
                 if next_number > number]
    if not intervals:
        return f'{topic} has too few messages to tell its rate'
    actual = 1e9 / median(intervals)
    if not _is_close(actual, hz):
        return f'{topic} was usually sent at {actual:.2f} Hz, not {hz}'
    return None


def _frame_period(recorded, expected):
    """How long after each other a frame's transforms were sent."""
    frame, period_s = expected['frame'], expected['seconds']
    held = recorded['topics'].get('/tf', {}).get('transforms', [])
    sent = [message[1] for message, transforms in zip(_messages(recorded, '/tf'), held)
            if any(child == frame for _, child, *_ in transforms)]
    if len(sent) < 2:
        return f'{frame} arrived too rarely to tell its period'
    shortest_s = min(b - a for a, b in zip(sent, sent[1:])) / 1e9
    # The recorder may have missed one in between, and there are only a few.
    periods = max(1, round(shortest_s / period_s))
    if not _is_close(shortest_s / periods, period_s):
        return f'{frame} was sent every {shortest_s:.2f} s, not {period_s}'
    return None


def _endpoints(recorded, kind, node, topic):
    return [e for e in recorded['endpoints']
            if (e['kind'], e['node'], e['topic']) == (kind, node, topic)]


def _messages(recorded, topic):
    return recorded['topics'].get(topic, {}).get('messages', [])


def _is_close(actual, intended):
    return abs(actual - intended) <= TOLERANCE * intended


# Half of the smallest injected difference, which is 27 Hz instead of 30.
TOLERANCE = 0.05

CHECKS = {
    'node_absent': _node_absent,
    'node_present': _node_present,
    'publishes': _publishes,
    'subscribes': _subscribes,
    'subscriber_qos': _subscriber_qos,
    'rate': _rate,
    'frame_period': _frame_period,
}
