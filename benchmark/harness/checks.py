"""
Whether a trial has the change that its scenario injects. Separate from the tool's rules, and never
about symptoms: dropping trials with unusual ones would select convenient trials.
"""


def why_invalid(observed, expected_processes, checks):
    """Return why a trial must be discarded, or None. `checks` come from the scenario's file."""
    dead = expected_processes - observed.processes
    if dead:
        return f'not running after the recording: {", ".join(sorted(dead))}'
    recorded = observed.read()
    for check in checks:
        (name, value), = check.items()
        failure = CHECKS[name](recorded, value)
        if failure:
            return f'recording check: {failure}'
    return None


def _node_absent(recorded, node):
    if not recorded['nodes']:
        return f'it shows no nodes at all, so the absence of {node} proves nothing'
    if node in recorded['nodes']:
        return f'{node} is still there'
    return None


CHECKS = {'node_absent': _node_absent}
