"""What the LLM is told: how to diagnose, and what was measured. It never gets a verdict."""
import yaml

from fault_diagnosis.frames import ALLOWED_SHARE

# From GLOSSARY.md, word for word.
DEFINITIONS = {
    'dead_node': (
        'An intended node that is not running, or is running but no longer responding: it neither '
        'publishes nor answers a read-only parameter call. A node running under another name is a '
        'wrong remap.'),
    'qos_mismatch': (
        'A publisher and subscriber on the same topic whose QoS settings are incompatible, so no '
        'data passes between them. A difference that is still compatible is not a fault.'),
    'slow_publisher': (
        'A node that has not hung, but publishes a topic below its minimum rate for a reason of '
        'its own, not because its input is slow. Several topics that one node still sends, but too '
        'slowly, are one fault, together with any frames that it sends too rarely.'),
    'stale_tf': (
        'A moving frame whose newest transform is older than its maximum age, or that never '
        'arrives. Its root cause can be a node upstream of the one publishing the transform.'),
    'wrong_remap': 'A node or topic running under a name other than the intended one.',
}

SYSTEM = f"""\
You diagnose a ROS 2 system from a recording: what was observed of it in one window. Find the root \
causes of what is wrong, if anything is.

You get the manifest, which states how the system is intended to be, and measurements of how it \
was. Compare them yourself: a measurement that departs from what is intended is a violation. What \
the manifest leaves out is not a violation. A rate can seem one message per publisher too low or \
too high, depending on when the window started.

A fault is a departure of the running system from its intended behaviour. There are five types:
{chr(10).join(f'- {name}: {definition}' for name, definition in DEFINITIONS.items())}

A root cause is a fault that is not itself the effect of another fault. A symptom is an observable \
effect of a fault. Fixing a root cause makes its symptoms recover. Data flows from publishers \
through topics to subscribers, so a node whose input is missing can fail to publish without being \
at fault. Name root causes only, and list their symptoms under what they explain.

There may be no fault, one fault or several separate ones. If the evidence doesn't show what \
caused a violation, leave it unexplained. That is an acceptable answer, and better than a guess.

Use the tools to look up more in the same recording. Measurements have IDs such as M1, and results \
of lookups have IDs such as E1. Cite only IDs that you have been given.

Finish by calling submit_diagnosis. For each root cause, give:
- fault_type and node: the node at fault, by its intended name
- topic: for a qos_mismatch, a slow_publisher, or a wrong_remap of a topic, which is then the \
intended topic. Leave it out if one slow publisher sends several topics too slowly
- frame: for a stale_tf, the child frame
- explains: the IDs of all the violations that it explains, both its own and its symptoms
- evidence: the IDs of the measurements and lookups that show it
- reason: one sentence

List every other violation under unexplained, with an unexplained_reason. If there is no \
violation, submit empty lists."""

PRESENCE = {'node_running': 'node {node}', 'publisher_exists': '{node} as a publisher of {topic}',
            'subscriber_exists': '{node} as a subscriber to {topic}'}


def starting_message(manifest, measurements):
    """Return the manifest and the measurements as text, without saying which are violations."""
    intended = {key: value for key, value in manifest.items() if value}
    checked = [m for m in measurements if m['status'] != 'not_run']
    not_run = [m for m in measurements if m['status'] == 'not_run']
    sections = [
        'Manifest:\n' + yaml.safe_dump(intended, sort_keys=False, width=1000).strip(),
        'Measurements:\n' + _lines(
            f'{m["id"]}: {_subject(m)}: {_value(m)} (intended: {_limit(m)})' for m in checked)]
    if not_run:
        sections.append('Checks that could not be run, so nothing is known about them:\n' + _lines(
            f'{m["id"]}: {_subject(m)}: {m["reason"]}' for m in not_run))
    return '\n\n'.join(sections)


def _lines(lines):
    return '\n'.join(lines) or 'none'


def _subject(m):
    check = m['check']
    if check in PRESENCE:
        return PRESENCE[check].format(**m)
    if check == 'qos_compatible':
        pair = ' and '.join(m[side] or f'an undiscovered {side}'
                            for side in ('publisher', 'subscriber'))
        return f'QoS of {pair} on {m["topic"]}'
    if check == 'min_rate':
        return f'rate of {m["topic"]}'
    return {'frame_parent': 'parent of frame {}', 'max_age': 'age of frame {}',
            'frame_arrives': 'frame {}'}[check].format(m['frame'])


def _value(m):
    # The report words this as a judgement.
    if m['check'] == 'max_age' and m['arrived']:
        return (f'{m["worst_age_s"]:.2f} s old at worst, and older than {m["max_age_s"]:g} s for '
                f'{m["over_limit_share"]:.0%} of the window')
    if m['check'] == 'qos_compatible' and m['setting']:
        return f'{m["value"]} ({m["setting"]})'
    return m['value']


def _limit(m):
    if m['check'] == 'max_age':
        return (f'at most {m["max_age_s"]:g} s old, except for up to '
                f'{ALLOWED_SHARE:.0%} of the window')
    return m['limit']
