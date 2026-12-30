"""The command line: `run` records and diagnoses, `record` and `diagnose` do one half each."""
import argparse
import json
import math
import secrets
import sys
from pathlib import Path

from fault_diagnosis.claude import EFFORTS, NAME_PREFIX, PRICES, Claude
from fault_diagnosis.dataflow import TF_TOPICS, TF_TYPE
from fault_diagnosis.files import (
    InputError, new_id, read_input, write_json, write_json_lines)
from fault_diagnosis.manifest import parse_manifest
from fault_diagnosis.ollama import DEFAULT_MODEL, DEFAULT_URL, Ollama
from fault_diagnosis.report import HYBRID, LLM_ONLY, RULES_ONLY, build_report, render


def main(argv=None):
    """Return 0 if the command finished, whatever it found, 2 if it could not and 130 on Ctrl+C."""
    arguments = _parser().parse_args(argv)
    try:
        arguments.command(arguments)
    except (InputError, OSError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('Stopped.', file=sys.stderr)
        return 130
    return 0


def _parser():
    parser = argparse.ArgumentParser(prog='fault-diagnosis', description=__doc__)
    commands = parser.add_subparsers(required=True, metavar='command')

    out = argparse.ArgumentParser(add_help=False)
    out.add_argument('--out', type=Path, default=Path('runs'), metavar='FOLDER',
                     help='where recordings and diagnoses are saved (default: runs)')
    manifest = argparse.ArgumentParser(add_help=False)
    manifest.add_argument('--manifest', type=Path, metavar='FILE',
                          help='YAML description of the intended system; without one, most '
                               'causes are only suspected')
    window = argparse.ArgumentParser(add_help=False)
    window.add_argument('--window', type=_positive, default=15.0, metavar='SECONDS',
                        help='how long to observe after discovery (default: 15)')

    variant = argparse.ArgumentParser(add_help=False)
    variant.add_argument('--variant', choices=[RULES_ONLY, LLM_ONLY, HYBRID], default=RULES_ONLY,
                         help='what diagnoses the recording; in the hybrid, an LLM reviews '
                              f"the rules' answer (default: {RULES_ONLY})")
    variant.add_argument('--model', default=DEFAULT_MODEL, metavar='NAME',
                         help=f'the model that {LLM_ONLY} and {HYBRID} use: a local one '
                              f'(default: {DEFAULT_MODEL}), or {" or ".join(PRICES)}, which '
                              'sends what was recorded to Anthropic and costs money')
    variant.add_argument('--effort', choices=EFFORTS,
                         help=f'how much a Claude model thinks (default: {EFFORTS[0]})')
    variant.add_argument('--max-dollars', type=_positive, metavar='DOLLARS',
                         help='stop a diagnosis by a Claude model before a request that could '
                              'bring its cost above this (default: no cap)')
    variant.add_argument('--seed', type=int, metavar='NUMBER',
                         help="a local model's seed (default: a random one, which is saved)")
    variant.add_argument('--ollama-url', default=DEFAULT_URL, metavar='URL',
                         help=f'where Ollama runs (default: {DEFAULT_URL})')

    run = commands.add_parser(
        'run', parents=[manifest, variant, window, out],
        help='record a running system and diagnose it')
    run.set_defaults(command=_run)
    record = commands.add_parser(
        'record', parents=[window, out], help='only save a recording; needs ROS')
    record.set_defaults(command=_record)
    diagnose = commands.add_parser(
        'diagnose', parents=[manifest, variant, out],
        help='diagnose a saved recording; needs no ROS')
    diagnose.add_argument('recording', type=Path)
    diagnose.set_defaults(command=lambda a: _diagnose(a.recording, a, _llm(a)))
    return parser


def _positive(text):
    value = float(text)
    if not (math.isfinite(value) and value > 0):
        raise argparse.ArgumentTypeError('must be more than 0')
    return value


def _run(arguments):
    # Fail on a bad manifest or a missing model now, not after the recording.
    types = {}
    if arguments.manifest:
        manifest = parse_manifest(read_input(arguments.manifest))
        types = dict.fromkeys(TF_TOPICS if manifest['frames'] else (), TF_TYPE)
        types |= {topic: expected.get('type') for topic, expected in manifest['topics'].items()}
    llm = _llm(arguments)
    _diagnose(_record(arguments, types), arguments, llm)


def _llm(arguments):
    """Return the LLM that the variant uses, or None. Raise InputError if it can't be used."""
    if arguments.variant == RULES_ONLY:
        return None
    if arguments.model.startswith(NAME_PREFIX):
        if arguments.seed is not None:
            raise InputError(f'{arguments.model} accepts no --seed')
        llm = Claude(arguments.model, arguments.effort or EFFORTS[0], arguments.max_dollars)
        # The hybrid still has the rules' answer.
        if llm.key_problem and arguments.variant == LLM_ONLY:
            raise InputError(llm.key_problem)
        return llm
    for option, value in (('--effort', arguments.effort), ('--max-dollars', arguments.max_dollars)):
        if value is not None:
            raise InputError(f'{option} is only for Claude models, not {arguments.model}')
    seed = secrets.randbelow(2**31) if arguments.seed is None else arguments.seed
    return Ollama(arguments.model, seed, arguments.ollama_url)


def _record(arguments, intended_types=None):
    # Only the recorder and its probe need ROS, so nothing else may import it.
    try:
        from fault_diagnosis.recorder import record
    except ModuleNotFoundError as error:
        raise InputError(f'recording needs ROS 2, but {error.name} is not installed') from error

    print(f'Recording for {arguments.window:g} s, once discovery settles...',
          file=sys.stderr)
    path = arguments.out / 'recordings' / f'{new_id()}.json'
    recording = record(arguments.window, intended_types or {},
                       on_window_open=lambda: print('Observing...', file=sys.stderr))
    write_json(path, recording, indent=None)
    print(f'Saved {path}', file=sys.stderr)
    return path


def _diagnose(recording_path, arguments, llm):
    recording = read_input(recording_path)
    manifest = read_input(arguments.manifest) if arguments.manifest else None
    report, transcript = build_report(
        recording, manifest, arguments.variant, llm,
        on_ask=lambda: print(f'Asking {llm.identity["model"]}...', file=sys.stderr))
    path = arguments.out / 'diagnoses' / report['report_id'] / 'report.json'
    if transcript:
        write_json_lines(path.with_name('transcript.jsonl'), transcript)
    write_json(path, report)
    # Print what was saved, so the two can't differ.
    print(render(json.loads(path.read_text(encoding='utf-8'))), end='')
    print(f'Saved {path}', file=sys.stderr)
