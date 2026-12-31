#!/usr/bin/env python3
"""
List what sets each scenario's recordings apart from healthy ones, to find leaks.

It compares the nodes, topics, types, QoS, parameters and log texts, but not the measurements, and
searches all of the text for words that would tell the answer. No diagnoser runs.
"""
import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

from harness.trial import recording_path
from scorer.inputs import InputError, read_trials
from scorer.scenarios import load_scenarios

HEALTHY = 'N1'
# "default" is no "fault". An ID can be a part of a name, such as run_B7.
TELLING = re.compile(
    r'(?<!de)fault|inject|benchmark|scenario|(?<![a-z0-9])[bhn]\d{1,2}(?![a-z0-9])', re.I)
# A number of its own, not one in a name such as panda_link1.
NUMBER = re.compile(r'(?<![\w.])\d+([.]\d+)?')
# What a QoS policy says if nothing special was chosen, or if ROS doesn't tell.
USUAL_QOS = {
    'history': 'unknown', 'depth': 0, 'deadline_ns': 2**63 - 1, 'lifespan_ns': 2**63 - 1,
    'liveliness': 'automatic', 'liveliness_lease_ns': 2**63 - 1}


def main(argv=None):
    """Return 0 if the recordings were compared, whatever was found, and 2 on errors."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folders', nargs='+', type=Path, metavar='FOLDER',
                        help=f'each holds a trials.json; together they need some of {HEALTHY}')
    try:
        print(_compare(parser.parse_args(argv).folders))
    except (InputError, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except (KeyError, TypeError, ValueError) as error:
        print(f'error: a recording is damaged: {error!r}', file=sys.stderr)
        return 2
    return 0


def _compare(folders):
    recordings = _read(folders)
    if HEALTHY not in recordings:
        raise InputError(f'there is no recording of {HEALTHY} to compare with')
    healthy = [_facts(r) for r in recordings[HEALTHY]]
    ever, always = set().union(*healthy), set.intersection(*healthy)
    lines = [f'Compared with {len(healthy)} recordings of {HEALTHY}.']
    for scenario, found in recordings.items():
        if scenario == HEALTHY:
            continue
        shown = [_facts(r) for r in found]
        new = Counter(fact for facts in shown for fact in facts - ever)
        gone = Counter(fact for facts in shown for fact in always - facts)
        lines += ['', f'## {scenario}', '',
                  f'{len(found)} recording{"s" if len(found) > 1 else ""}.', '']
        lines += [f'- {kind}: {fact}' + (f' ({count} of {len(found)} recordings)'
                                         if count < len(found) else '')
                  for kind, counts in (('new', new), ('gone', gone))
                  for fact, count in sorted(counts.items())] or ['No difference.']
    telling = {f'- {scenario}: {text}' for scenario, found in recordings.items()
               for r in found for text in _texts(r) if TELLING.search(text)}
    return '\n'.join([*lines, '', '## Telling words', '', *(sorted(telling) or ['None.'])])


def _read(folders):
    """Return {scenario: recordings}, in the order of the scenario files."""
    scenarios = load_scenarios(Path(__file__).parent / 'scenarios')
    found = {}
    for folder in folders:
        read_trials(folder / 'trials.json', scenarios)  # refuse a damaged log
        log = json.loads((folder / 'trials.json').read_text(encoding='utf-8'))
        for entry in log['recordings']:
            found.setdefault(entry['scenario'], []).append(json.loads(
                recording_path(folder, entry['id']).read_text(encoding='utf-8')))
    return {s: found[s] for s in scenarios if s in found}


def _facts(recording):
    """Return what a recording shows, apart from its measurements, as lines of text."""
    facts = {f'node {node}' for node in recording['nodes']}
    answers = {True: 'answers', False: 'does not answer', None: 'could not be asked'}
    facts |= {f'{node} {answers[a]}' for node, a in recording['responding'].items()}
    facts |= {_endpoint(e) for e in recording['endpoints']}
    facts |= {f'parameter {node} {name} = {p["value"]} ({p["description"]})'
              for node, held in recording.get('parameters', {}).items()
              for name, p in (held or {}).items()}
    for topic, held in recording['topics'].items():
        facts.add(f'{topic} is {"heard" if held["messages"] else "silent"}'
                  + (f', {held["problem"]}' if held['problem'] else ''))
        # A cycle's number and duration are never the same twice.
        facts |= {f'log {logger} [{level}] {NUMBER.sub("#", text)}'
                  for logger, level, text in held.get('logs', [])}
        facts |= {f'frame {child} in {parent} on {topic}' for transforms in
                  held.get('transforms', []) for parent, child, *_ in transforms}
    for change in recording.get('changes', []):
        what = (f'node {change["node"]}' if 'node' in change else _endpoint(change['endpoint']))
        facts.add(f'{change["change"]} during the window: {what}')
    return facts


def _endpoint(e):
    qos = ', '.join(f'{name} {value}' for name, value in e['qos'].items()
                    if value != USUAL_QOS.get(name))
    return f'{e["kind"]} {e["node"]} on {e["topic"]} ({e.get("type")}), {qos}'


def _texts(value):
    """Return every text anywhere in a recording, the keys too."""
    if isinstance(value, dict):
        return [text for key, held in value.items() for text in (key, *_texts(held))]
    if isinstance(value, list):
        return [text for held in value for text in _texts(held)]
    return [value] if isinstance(value, str) else []


if __name__ == '__main__':
    sys.exit(main())
