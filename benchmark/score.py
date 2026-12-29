#!/usr/bin/env python3
"""Score saved reports into the benchmark's tables and the README's result sentence."""
import argparse
import sys
from pathlib import Path

from scorer.inputs import InputError, read_run, read_trials
from scorer.results import render
from scorer.scenarios import load_scenarios


def main(argv=None):
    """Return 0 if the reports were scored, even if some are missing, and 2 if they can't be."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--trials', type=Path, required=True, metavar='FILE',
                        help="the harness's log, which links each recording to its scenario")
    parser.add_argument('--local', type=Path, required=True, metavar='FOLDER',
                        help='reports of the rules and the local model')
    parser.add_argument('--reference', type=Path, metavar='FOLDER',
                        help='reports of the reference model')
    parser.add_argument('--no-manifest', type=Path, metavar='FOLDER',
                        help='reports made without a manifest')
    arguments = parser.parse_args(argv)
    try:
        scenarios = load_scenarios(Path(__file__).parent / 'scenarios')
        trials = read_trials(arguments.trials, scenarios)
        folders = {'local': arguments.local, 'reference': arguments.reference,
                   'no-manifest': arguments.no_manifest}
        runs = {name: read_run(name, folder, trials, scenarios)
                for name, folder in folders.items() if folder}
    except InputError as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    print(render(scenarios, trials, runs), end='')
    return 0


if __name__ == '__main__':
    sys.exit(main())
