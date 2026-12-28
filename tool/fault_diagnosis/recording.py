"""
The recording format: one JSON file, written by the recorder and read by the diagnosis.

`nodes` and `endpoints` are the graph at the end of the window. `changes` lists what appeared
and disappeared during it. An endpoint's `node` is null if it was never discovered.
"""
import json

from fault_diagnosis.files import InputError

SCHEMA_VERSION = 1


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
                         'its nodes or endpoints are missing or malformed')
    return recording


def _has_graph(recording):
    nodes, endpoints = recording.get('nodes'), recording.get('endpoints')
    return (
        isinstance(nodes, list) and all(isinstance(node, str) for node in nodes)
        and isinstance(endpoints, list)
        and all(isinstance(e, dict)
                and isinstance(e.get('kind'), str)
                and isinstance(e.get('topic'), str)
                and 'node' in e and isinstance(e['node'], (str, type(None)))
                for e in endpoints))
