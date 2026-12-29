"""Reads and validates the manifest, the statement of what the system should look like."""
import re
import sys

import yaml

from fault_diagnosis.files import InputError

NAME = re.compile(r'(/[A-Za-z_][A-Za-z0-9_]*)+')
TYPE = re.compile(r'[A-Za-z][A-Za-z0-9_]*/msg/[A-Za-z][A-Za-z0-9]*')
FRAME = re.compile(r'[^/\s*]\S*')


class _Invalid(Exception):
    pass


class _Loader(yaml.SafeLoader):
    """A safe loader that rejects repeated keys, which YAML would silently merge."""

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _ in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                if key_node.value in seen:
                    raise _Invalid(f'{key_node.value} appears twice, '
                                   f'the second time on line {key_node.start_mark.line + 1}')
                seen.add(key_node.value)
        return super().construct_mapping(node, deep)


def parse_manifest(file):
    """
    Return the manifest in an InputFile, or raise InputError.

    The result always has `nodes`, `topics` and `frames`. Inside a topic or frame, a field that
    was left out is absent. `given` tells it from what is expected without a manifest.
    """
    try:
        return _manifest(yaml.load(file.content, _Loader))
    except _Invalid as error:
        raise InputError(f'manifest {file.path}: {error}') from error
    # PyYAML lets a ValueError out for a value such as the date 2024-99-99.
    except (yaml.YAMLError, ValueError) as error:
        raise InputError(f'manifest {file.path} is not valid YAML: {error}') from error


def _manifest(data):
    if data is None:
        raise _Invalid('the file is empty')
    data = _fields(data, 'the manifest', {
        'nodes': _names, 'topics': _topics, 'frames': _frames})
    if 'nodes' in data:
        _check_nodes_are_listed(data)
    return {'given': True, 'nodes': [], 'topics': {}, 'frames': [], **data}


def _topics(value, where):
    if not isinstance(value, dict):
        raise _Invalid(f'{where} must be a mapping')
    return {_name(name, where): _topic(topic, f'{where}.{name}') for name, topic in value.items()}


def _topic(value, where):
    topic = _fields(value, where, {
        'type': _matching(TYPE, 'a message type such as std_msgs/msg/String'),
        'publishers': _names,
        'subscribers': _names,
        'min_rate_hz': _positive_number,
        'reliability': _one_of('reliable', 'best_effort'),
        'durability': _one_of('volatile', 'transient_local'),
    })
    if topic.get('publishers') == [] and 'min_rate_hz' in topic:
        raise _Invalid(f'{where} has a min_rate_hz but an empty list of publishers')
    return topic


def _frames(value, where):
    frames = [_frame(frame, f'{where}[{i}]') for i, frame in enumerate(_list(value, where))]
    children = [frame['child'] for frame in frames if 'child' in frame]
    for child in children:
        if children.count(child) > 1:
            raise _Invalid(f'{where} lists the child {child!r} twice; a frame has one parent')
    parents = {f['child']: f['parent'] for f in frames if 'child' in f and 'parent' in f}
    for child in parents:
        ancestor = parents[child]
        for _ in parents:
            if ancestor == child:
                raise _Invalid(f'{where} form a circle through {child!r}')
            ancestor = parents.get(ancestor)
    return frames


def _frame(value, where):
    frame_name = _matching(FRAME, 'a frame name without a leading slash')
    frame = _fields(value, where, {
        'parent': frame_name,
        'child': frame_name,
        'publisher': _name,
        'max_age_s': _positive_number,
        'static': _boolean,
    })
    if 'parent' in frame and frame['parent'] == frame.get('child'):
        raise _Invalid(f'{where} has {frame["child"]!r} as its own parent')
    if frame.get('static') and 'max_age_s' in frame:
        raise _Invalid(f'{where} is static, so it cannot have a max_age_s')
    return frame


def _check_nodes_are_listed(data):
    users = [(f'topics.{name}.{field}', node)
             for name, topic in data.get('topics', {}).items()
             for field in ('publishers', 'subscribers')
             for node in topic.get(field, [])]
    users += [(f'frames[{i}].publisher', frame['publisher'])
              for i, frame in enumerate(data.get('frames', [])) if 'publisher' in frame]
    for where, node in users:
        if node not in data['nodes']:
            raise _Invalid(f'{where} names {node}, which is not in nodes')


def _fields(value, where, parsers):
    """Parse a mapping whose fields are all optional. An empty field counts as left out."""
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise _Invalid(f'{where} must be a mapping')
    for field in value:
        if field not in parsers:
            raise _Invalid(
                f'{where} has an unknown field {field!r}; the known ones are {", ".join(parsers)}')
    prefix = '' if where == 'the manifest' else f'{where}.'
    return {field: parsers[field](item, prefix + field)
            for field, item in value.items() if item is not None}


def _list(value, where):
    if not isinstance(value, list):
        raise _Invalid(f'{where} must be a list')
    return value


def _names(value, where):
    names = [_name(name, where) for name in _list(value, where)]
    for name in names:
        if names.count(name) > 1:
            raise _Invalid(f'{where} lists {name} twice')
    return names


def _matching(pattern, description):
    def parse(value, where):
        if not isinstance(value, str) or not pattern.fullmatch(value):
            raise _Invalid(f'{where}: {value!r} is not {description}')
        return value
    return parse


_name = _matching(NAME, 'a fully qualified name such as /camera_driver (wildcards are not allowed)')


def _one_of(*choices):
    def parse(value, where):
        if value not in choices:
            raise _Invalid(f'{where} must be {" or ".join(choices)}, not {value!r}')
        return value
    return parse


def _positive_number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not 0 < value <= sys.float_info.max:
        raise _Invalid(f'{where} must be a number above 0, not {value!r}')
    return value


def _boolean(value, where):
    if not isinstance(value, bool):
        raise _Invalid(f'{where} must be true or false, not {value!r}')
    return value
