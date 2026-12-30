"""
What the LLM is told: how to diagnose, and what was measured.

It only gets a verdict on the measurements if it reviews the rules' answer.
"""
import yaml

from fault_diagnosis.frames import ALLOWED_SHARE
from fault_diagnosis.orphans import name_nodes
from fault_diagnosis.rules import possible_topics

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
the manifest leaves out is not a violation. For a qos_mismatch, compare the \
publisher's reliability and durability with the manifest's: if they are the same, the subscriber \
is at fault, as it asks for more than intended; if not, the publisher is."""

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
through topics to subscribers, so a node whose input is missing or slow can publish nothing, or \
too slowly, without being at fault. Frames are input and output too: a node that publishes a frame \
can make it from what it subscribes to, and one that subscribes to /tf can stop or slow down if a \
frame there is too old. Name root causes only, and list their symptoms under what they explain.

There may be no fault, one fault or several separate ones. If the evidence doesn't show what \
caused a violation, leave it unexplained. That is an acceptable answer, and better than a guess.

Use the tools to look up more in the same recording. Measurements have IDs such as M1, and results \
of lookups have IDs such as E1. Cite only IDs that you have been given.

Write at most a few short sentences before a call, and don't go over the same point twice: a reply \
that gets too long is cut off, and the diagnosis is lost. Submit once you can explain every \
violation, or can say why you can't.

Finish by calling submit_diagnosis. For each root cause, give:
- fault_type and node: the node at fault, by its intended name
- topic: required for a qos_mismatch, a slow_publisher, and a wrong_remap of a topic, which is \
then the intended topic. Leave it out only if one slow publisher sends several topics too slowly
- frame: for a stale_tf, the child frame. If several frames of one node are too old, that is one \
root cause: give any one of them here, and the violations of all of them under explains
- explains: the IDs of all the violations that it explains, both its own and its symptoms, even \
those that are evidence too
- evidence: the IDs of the measurements and lookups that show it
- reason: one sentence
{unknown_name}
List every other violation under unexplained, with an unexplained_reason. If there is no \
violation, submit empty lists.

An example, from another system. On a survey boat, /gps sends /fix, and /navigator makes /course \
and the frame hull from it. /sonar sends /depth to /mapper. These are violations:
M3: rate of /fix: 2.00 Hz (at least 8 Hz)
M4: rate of /course: 2.00 Hz (at least 8 Hz)
M7: age of frame hull: 0.50 s old at worst, and older than 0.2 s for 60% of the window
M9: QoS of /sonar and /mapper on /depth: incompatible (reliability)
/navigator can't be faster than its input, so M4 and M7 are symptoms of M3. No data flows from \
/gps to /depth, so M9 has a cause of its own. /sonar offers best effort, as intended, so /mapper \
is at fault. That gives two root causes:
- fault_type slow_publisher, node /gps, topic /fix, explains M3, M4 and M7, evidence M3
- fault_type qos_mismatch, node /mapper, topic /depth, explains M9, evidence M9"""

PRESENCE = {'node_running': 'node {node}', 'publisher_exists': '{node} as a publisher of {topic}',
            'subscriber_exists': '{node} as a subscriber to {topic}'}


def starting_message(manifest, measurements, observations, rules_answer=None):
    """
    Return the manifest and the measurements as text, without saying which are violations.

    Without a manifest, return the observations instead of it. If there is an answer of the rules
    to review, add it with the violations, and leave out the observations, which no rule checks.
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
        sections.append('Observations:\n' + (
            _lines(
                # The ages of frames are among the measurements, and are worded as a judgement here.
                o['text'] for o in observations if o['kind'] != 'frame_age')
            if rules_answer is None else 'not listed here; look them up with the tools'))
    if rules_answer is not None:
        sections += _review(measurements, rules_answer)
    return '\n\n'.join(sections)


def _review(measurements, rules_answer):
    """Return the violations, and what the rules make of them."""
    by_id = {m['id']: m for m in measurements}
    sections = [
        'The rules of this tool compared these measurements with their limits, and found these '
        'violations:\n' + _lines(f'{m["id"]} ({m["label"]}): {m["reason"]}'
                                 for m in measurements if m['status'] == 'failed'),
        'The measurements are reliable, and so is this list: you cannot remove a violation from '
        'it, change one or add one. The rules then explained the violations. Their explanation '
        'may be wrong, so check it.']
    causes = rules_answer['root_causes']
    sections.append(
        'Root causes, according to the rules:\n' + _lines(_cause(c, by_id) for c in causes)
        if causes else 'The rules named no root cause.')
    if rules_answer['dismissed_symptoms']:
        sections.append('Dismissed as symptoms by the rules:\n' + _lines(
            f'{d["measurement"]}: {d["reason"]}' for d in rules_answer['dismissed_symptoms']))
    sections += [f'The rules left {u["measurement"]} unexplained: {u["reason"]}'
                 for u in rules_answer['unexplained_reasons']]
    sections.append(
        'Submit your own diagnosis, even if you agree with the rules. You can change which '
        'violations are causes or symptoms, and the fault type and location of each root cause. '
        'Each violation must be under explains of a root cause or under unexplained.')
    return sections


def _cause(cause, by_id):
    location = cause['location']
    topic = cause['topic'] or ' or '.join(possible_topics(cause, by_id))
    if isinstance(location, list):
        location = ' or '.join(location)
    where = [f'node: {location or "unknown"}']
    where += [f'topic: {topic}'] if topic else []
    where += [f'frame: {cause["frame"]}'] if cause['frame'] else []
    symptoms = cause['should_recover']
    return (f'- {cause["fault_type"]}, {", ".join(where)} ({cause["label"]}). '
            f'Evidence: {", ".join(cause["evidence"])}.'
            + (f' Symptoms: {", ".join(symptoms)}' if symptoms else ''))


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
