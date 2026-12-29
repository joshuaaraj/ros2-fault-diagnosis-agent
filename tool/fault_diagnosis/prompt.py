"""What the LLM is told: how to diagnose, and what was measured. It never gets a verdict."""
import yaml

from fault_diagnosis.frames import ALLOWED_SHARE
from fault_diagnosis.orphans import name_nodes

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

WITH_MANIFEST = """\
You get the manifest, which states how the system is intended to be, and measurements of how it \
was. Compare them yourself: a measurement that departs from what is intended is a violation. What \
the manifest leaves out is not a violation."""

WITHOUT_MANIFEST = """\
There is no manifest, so nobody has stated how the system is intended to be. You get measurements \
of how it was, each with what was expected: what the system itself seems to intend, or a default \
of this tool. Compare them yourself: a measurement that departs from what was expected is a \
violation, but the expectation can be wrong. You also get observations: facts that nothing says \
are intended or not. They are not violations, but can help to explain one."""

UNKNOWN_NAME = """
If a dead node was never seen, nobody knows its name. Then leave out node, and give the topic that \
it should publish.
"""


def system_message(given):
    """Return how to diagnose. `given` says whether there is a manifest."""
    return _SYSTEM.format(
        intent=WITH_MANIFEST if given else WITHOUT_MANIFEST,
        faults='\n'.join(f'- {name}: {definition}' for name, definition in DEFINITIONS.items()),
        unknown_name='' if given else UNKNOWN_NAME)


_SYSTEM = """\
You diagnose a ROS 2 system from a recording: what was observed of it in one window. Find the root \
causes of what is wrong, if anything is.

{intent} A rate can seem one message per publisher too low or \
too high, depending on when the window started.

A fault is a departure of the running system from its intended behaviour. There are five types:
{faults}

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
{unknown_name}
List every other violation under unexplained, with an unexplained_reason. If there is no \
violation, submit empty lists."""

PRESENCE = {'node_running': 'node {node}', 'publisher_exists': '{node} as a publisher of {topic}',
            'subscriber_exists': '{node} as a subscriber to {topic}'}


def starting_message(manifest, measurements, observations):
    """
    Return the manifest and the measurements as text, without saying which are violations.

    Without a manifest, return the observations instead of it.
    """
    given = manifest['given']
    checked = [m for m in measurements if m['status'] != 'not_run']
    not_run = [m for m in measurements if m['status'] == 'not_run']
    sections = []
    if given:
        intended = {key: value for key, value in manifest.items() if value and key != 'given'}
        sections.append('Manifest:\n' + yaml.safe_dump(
            intended, sort_keys=False, width=1000).strip())
    limit = 'intended' if given else 'expected'
    sections.append('Measurements:\n' + _lines(
        f'{m["id"]}: {_subject(m)}: {_value(m)} ({limit}: {_limit(m)})' for m in checked))
    if not_run:
        sections.append('Checks that could not be run, so nothing is known about them:\n' + _lines(
            f'{m["id"]}: {_subject(m)}: {m["reason"]}' for m in not_run))
    if not given:
        sections.append('Observations:\n' + _lines(
            # The ages of frames are among the measurements, and are worded as a judgement here.
            o['text'] for o in observations if o['kind'] != 'frame_age'))
    return '\n\n'.join(sections)


def _lines(lines):
    return '\n'.join(lines) or 'none'


def _subject(m):
    check = m['check']
    if check in PRESENCE:
        return PRESENCE[check].format(**m)
    if check == 'topic_published':
        return (f'publisher of {m["topic"]}, to which '
                f'{name_nodes(m["subscribers"], "subscribes")}')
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
                f'{ALLOWED_SHARE:.0%} of the window'
                + (", which is this tool's default" if m['default_limit'] else ''))
    return m['limit']
