"""
Whether a trial has the change that its scenario injects. Separate from the tool's rules, and never
about symptoms: dropping trials with unusual ones would select convenient trials.
"""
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


def _parameter(recorded, expected):
    node, name = expected['node'], expected['name']
    given = (recorded['parameters'].get(node) or {}).get(name)
    if given is None:
        return f'{node} did not give its {name}'
    if given['value'] != expected['value']:
        return f'{name} of {node} is {given["value"]}, not {expected["value"]}'
    return None


def _rate(recorded, expected):
    """How often a topic was sent. The sequence numbers count what the recorder missed too."""
    topic, hz = expected['topic'], expected['hz']
    numbered = [(sent, number) for _, sent, number, _ in _messages(recorded, topic)
                if number is not None]
    if len(numbered) < 2:
        return f'{topic} has too few messages to tell its rate'
    (first_ns, first), (last_ns, last) = min(numbered), max(numbered)
    actual = (last - first) / ((last_ns - first_ns) / 1e9)
    if not _is_close(actual, hz):
        return f'{topic} was sent at {actual:.2f} Hz, not {hz}'
    return None


def _frame_period(recorded, expected):
    """How long after each other a frame's transforms were sent."""
    frame, period_s = expected['frame'], expected['seconds']
    held = recorded['topics'].get('/tf', {}).get('transforms', [])
    sent = [message[1] for message, transforms in zip(_messages(recorded, '/tf'), held)
            if any(child == frame for _, child, *_ in transforms)]
    if len(sent) < 2:
        return f'{frame} arrived too rarely to tell its period'
    # The shortest, as one that the recorder missed makes a gap look longer.
    actual = min(b - a for a, b in zip(sent, sent[1:])) / 1e9
    if not _is_close(actual, period_s):
        return f'{frame} was sent every {actual:.2f} s, not {period_s}'
    return None


def _endpoints(recorded, kind, node, topic):
    return [e for e in recorded['endpoints']
            if (e['kind'], e['node'], e['topic']) == (kind, node, topic)]


def _messages(recorded, topic):
    return recorded['topics'].get(topic, {}).get('messages', [])


def _is_close(actual, intended):
    return abs(actual - intended) <= TOLERANCE * intended


# Far below the difference from a healthy pipeline, for every rate and period that is injected.
TOLERANCE = 0.2

CHECKS = {
    'node_absent': _node_absent,
    'node_present': _node_present,
    'publishes': _publishes,
    'subscribes': _subscribes,
    'subscriber_qos': _subscriber_qos,
    'parameter': _parameter,
    'rate': _rate,
    'frame_period': _frame_period,
}
