"""
The recording format: one JSON file, written by the recorder and read by the diagnosis.

`nodes` and `endpoints` are the graph at the end of the window. `changes` lists what appeared
and disappeared during it. An endpoint's `node` is null if it was never discovered.

`qos_pairs` holds ROS's own compatibility result for every publisher and subscriber that share a
topic, so the diagnosis doesn't need ROS to judge them. A pair names its endpoints by `gid`.
"""
import json

from fault_diagnosis.files import InputError

SCHEMA_VERSION = 2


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
    if not _has_graph(recording):
        raise InputError(f'{file.path} is not a complete recording: '
                         'its nodes, endpoints or QoS pairs are missing or malformed')
    return recording


def _has_graph(recording):
    nodes, endpoints = recording.get('nodes'), recording.get('endpoints')
    return (
        isinstance(nodes, list) and all(isinstance(node, str) for node in nodes)
        and isinstance(endpoints, list)
        and all(isinstance(e, dict)
                and isinstance(e.get('kind'), str)
                and isinstance(e.get('topic'), str)
                and isinstance(e.get('type'), str)
                and isinstance(e.get('gid'), str)
                and isinstance(e.get('qos'), dict)
                and {'reliability', 'durability'} <= e['qos'].keys()
                and 'node' in e and isinstance(e['node'], (str, type(None)))
                for e in endpoints)
        and _has_pairs(recording.get('qos_pairs'), {e['gid'] for e in endpoints}))


def _has_pairs(pairs, gids):
    return (
        isinstance(pairs, list)
        and all(isinstance(p, dict)
                and isinstance(p.get('publisher'), str) and p['publisher'] in gids
                and isinstance(p.get('subscriber'), str) and p['subscriber'] in gids
                and p.get('compatibility') in ('ok', 'warning', 'error')
                and isinstance(p.get('reason'), str)
                for p in pairs))
