"""Finds the node, topic or frame that an LLM means, among those in the manifest and live graph."""
import difflib

from fault_diagnosis.blind_spots import seen_endpoints
from fault_diagnosis.checks import listed_nodes
from fault_diagnosis.frames import heard_frames

# How many valid names an error lists, the most similar first.
SHOWN = 20


class UnknownName(Exception):
    """A name that doesn't exist. The message is shown to the LLM."""


class Names:
    def __init__(self, recording, manifest):
        endpoints = seen_endpoints(recording)
        frames = [f for f in manifest['frames'] if 'child' in f]
        self._known = {
            'node': {
                *listed_nodes(manifest), *(f['publisher'] for f in frames if 'publisher' in f),
                *recording['nodes'], *(c['node'] for c in recording['changes'] if 'node' in c),
                *(e['node'] for e in endpoints if e['node'])},
            'topic': {
                *manifest['topics'], *recording['topics'], *(e['topic'] for e in endpoints)},
            'frame': {*(f['child'] for f in frames), *heard_frames(recording)},
        }
        # ROS names a node's logger after the node, with dots for slashes.
        self._loggers = {
            node.strip('/').replace('/', '.'): node for node in self._known['node']}

    def logging_node(self, logger):
        """Return the node that a logger, or a logger above it, is named after, or None."""
        while logger:
            if logger in self._loggers:
                return self._loggers[logger]
            logger = logger.rpartition('.')[0]
        return None

    def find(self, kind, name):
        """Return the full name of a `node`, `topic` or `frame`, or raise UnknownName."""
        known = self._known[kind]
        if not isinstance(name, str):
            raise UnknownName(f'the {kind} must be a name, not {name!r}')
        # TF ignores a leading slash; elsewhere, one is part of every name.
        for candidate in (name, name.lstrip('/') if kind == 'frame' else f'/{name}'):
            if candidate in known:
                return candidate
        if not known:
            raise UnknownName(f'there is no {kind} {name!r}, nor any other {kind}')
        similar = difflib.get_close_matches(name, sorted(known), n=5, cutoff=0.5)
        shown = [*similar, *sorted(known - set(similar))][:SHOWN]
        more = f' and {len(known) - len(shown)} more' if len(known) > len(shown) else ''
        raise UnknownName(
            f'there is no {kind} {name!r}; the {kind}s are {", ".join(shown)}{more}')
