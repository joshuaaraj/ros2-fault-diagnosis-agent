"""
The recording format: one JSON file, written by the recorder and read by the diagnosis.

`nodes` and `endpoints` are the graph at the end of the window. `changes` lists what appeared
and disappeared during it. An endpoint's `node` is null if it was never discovered.

`responding` says for each of those nodes whether it answered a parameter call just after the
window. It is null if the node couldn't be asked, such as one without parameter services.

`parameters` holds the parameters of each of those nodes by name, as `value` and `description`. It
is null for a node that didn't give them in time. A recording may leave it out.

`qos_pairs` holds ROS's own compatibility result for every publisher and subscriber that share a
topic, so the diagnosis doesn't need ROS to judge them. A pair names its endpoints by `gid`.

`topics` holds what the probe heard on each topic, from shortly before the window to shortly after
it. A message is `[arrived_ns, sent_ns, sequence_number, header_stamp_ns]`, all but the last from
the middleware, but not its contents, apart from the topics below. The number and the stamp are null
if there is none. `problem` says why messages may be missing for another reason than loss, such as a
type that isn't installed. Times are nanoseconds since 1970, as is `window_start_ns`.

`probe_stopped` is null, or left out, unless the probe stopped listening to every topic before the
end. Then it holds the `reason`, and `t_s`, the time in seconds from the start of the window.

The topics /tf and /tf_static are kept in full. Their `transforms` hold a list for each message,
with a `[parent, child, stamp_ns, translation, rotation]` for each transform in it.

The topic /rosout holds what the nodes logged. Its `logs` hold a `[logger, level, text]` for each
message, with the level as ROS's number. The file, function and line that logged it are never
stored. A recording may leave out `logs`.
"""
import json

from fault_diagnosis.files import InputError

SCHEMA_VERSION = 5


def parse_recording(file):
    """Return the recording in an InputFile, or raise InputError."""
    try:
        recording = json.loads(file.content)
    except ValueError as error:
        raise InputError(f'{file.path} is not a recording: {error}') from error
    if not isinstance(recording, dict) or 'schema_version' not in recording:
        raise InputError(f'{file.path} is not a recording')
    version = recording['schema_version']
    if version != SCHEMA_VERSION:
        raise InputError(
            f'{file.path} has recording format {version!r}; this tool reads {SCHEMA_VERSION}')
    if not (_has_graph(recording) and _has_messages(recording)):
        raise InputError(f'{file.path} is not a complete recording: its nodes, answers, '
                         'parameters, endpoints, QoS pairs, topics or changes are missing or '
                         'malformed')
    return recording


def log_entry(message):
    """
    Return what is recorded of a message on /rosout.

    The file, function and line are about the source code, not the system.
    """
    return [message.name, message.level, message.msg]


def _has_graph(recording):
    nodes, endpoints = recording.get('nodes'), recording.get('endpoints')
    return (
        isinstance(nodes, list) and all(isinstance(node, str) for node in nodes)
        and _has_answers(recording.get('responding'), nodes)
        and _has_parameters(recording.get('parameters', {}), nodes)
        and isinstance(endpoints, list)
        and all(_is_endpoint(e) for e in endpoints)
        and _has_pairs(recording.get('qos_pairs'), {e['gid'] for e in endpoints}))


def _has_answers(responding, nodes):
    return (
        isinstance(responding, dict) and responding.keys() == set(nodes)
        and all(isinstance(answered, (bool, type(None))) for answered in responding.values()))


def _has_parameters(by_node, nodes):
    return (
        isinstance(by_node, dict) and by_node.keys() <= set(nodes)
        and all(found is None or isinstance(found, dict)
                and all(isinstance(p, dict) and 'value' in p for p in found.values())
                for found in by_node.values()))


def _is_endpoint(e):
    return (
        isinstance(e, dict)
        and isinstance(e.get('kind'), str)
        and isinstance(e.get('topic'), str)
        and isinstance(e.get('type'), str)
        and isinstance(e.get('gid'), str)
        and isinstance(e.get('qos'), dict)
        and {'reliability', 'durability'} <= e['qos'].keys()
        and 'node' in e and isinstance(e['node'], (str, type(None))))


def _has_messages(recording):
    topics, changes = recording.get('topics'), recording.get('changes')
    return (
        isinstance(recording.get('window_start_ns'), int)
        and isinstance(recording.get('window_s'), (int, float)) and recording['window_s'] > 0
        and isinstance(changes, list)
        and all(isinstance(c, dict) and ('endpoint' not in c or _is_endpoint(c['endpoint']))
                for c in changes)
        and _is_stop(recording.get('probe_stopped'))
        and isinstance(topics, dict)
        and all(isinstance(t, dict)
                and isinstance(t.get('problem', 0), (str, type(None)))
                and isinstance(t.get('messages'), list)
                and all(_is_message(m) for m in t['messages'])
                and ('transforms' not in t or _has_transforms(t))
                and ('logs' not in t or _has_logs(t))
                for t in topics.values()))


def _is_stop(stopped):
    return stopped is None or (
        isinstance(stopped, dict) and isinstance(stopped.get('reason'), str)
        and isinstance(stopped.get('t_s'), (int, float)))


def _is_message(message):
    return (
        isinstance(message, list) and len(message) == 4
        and all(isinstance(value, int) for value in message[:2])
        and all(isinstance(value, (int, type(None))) for value in message[2:]))


def _has_transforms(topic):
    held = topic['transforms']
    return (
        isinstance(held, list) and len(held) == len(topic['messages'])
        and all(isinstance(transforms, list) and all(_is_transform(t) for t in transforms)
                for transforms in held))


def _has_logs(topic):
    logs = topic['logs']
    return (
        isinstance(logs, list) and len(logs) == len(topic['messages'])
        and all(isinstance(entry, list) and len(entry) == 3 and isinstance(entry[0], str)
                and isinstance(entry[1], int) and isinstance(entry[2], str) for entry in logs))


def _is_transform(transform):
    return (
        isinstance(transform, list) and len(transform) == 5
        and isinstance(transform[0], str) and isinstance(transform[1], str)
        and isinstance(transform[2], int))


def _has_pairs(pairs, gids):
    return (
        isinstance(pairs, list)
        and all(isinstance(p, dict)
                and isinstance(p.get('publisher'), str) and p['publisher'] in gids
                and isinstance(p.get('subscriber'), str) and p['subscriber'] in gids
                and p.get('compatibility') in ('ok', 'warning', 'error')
                and isinstance(p.get('reason'), str)
                for p in pairs))
