#!/usr/bin/env python3
"""
Play one shot of the storyboard on screen, ready to film.

1  the healthy pipeline: the arm cycles
2  a wrong remap at the detector: the arm is parked, but all five nodes are up
3  the tool diagnoses it
4  the remap is removed: the arm moves again
5  a hard scenario: what the rules and the hybrid answered, and the scores
stop  remove the pipeline and RViz
"""
import argparse
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import textwrap
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmark'))

from scorer.inputs import read_run, read_trials  # noqa: E402
from scorer.scenarios import load_scenarios  # noqa: E402

PIPELINE, RVIZ = 'demo-pipeline', 'film-rviz'
NODES = {'/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher'}
READY_S = 40
REMOVED_S = 10

# These are shown as they are run, from the repo's root.
LAUNCH = """\
docker run -d --rm --init --name demo-pipeline \\
  --network none --ipc shareable demo-pipeline"""
REMAP = '-r /camera/image:=/camera/image_raw'
LAUNCH_FAULTY = f"""{LAUNCH} \\
  ros2 launch demo_pipeline pipeline.launch.py \\
  object_detector_args:="{REMAP}\""""
LIST_NODES = """\
docker exec demo-pipeline /ros_entrypoint.sh \\
  ros2 node list --no-daemon --spin-time 2"""
DIAGNOSE = """\
docker run --rm --init \\
  --network container:demo-pipeline --ipc container:demo-pipeline \\
  -v "$PWD/pipeline/manifest.yaml:/work/manifest.yaml:ro" \\
  -v "$PWD/runs:/work/runs" \\
  fault-diagnosis run --manifest manifest.yaml"""
REMOVE = 'docker rm -f demo-pipeline'

RESULTS = ROOT / 'docs' / 'benchmark' / 'results'
SCENARIO, TRIAL = 'H1', 1  # chosen before the run
VARIANTS = 'rules-only', 'hybrid'
WIDTH = 80  # what fits beside RViz


class ShotError(Exception):
    """A shot can't be played or filmed. The message is shown as it is."""


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('shot', choices=[*SHOTS, 'stop'])
    shot = parser.parse_args().shot
    try:
        if shot == 'stop':
            remove(RVIZ, PIPELINE)
        else:
            clear_screen()
            SHOTS[shot]()
    except ShotError as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0


def show_healthy():
    remove(RVIZ, PIPELINE)
    launch(LAUNCH, on_screen=True)
    wait_until_arm_moves()


def show_fault():
    remove(RVIZ, PIPELINE)
    launch(LAUNCH_FAULTY, on_screen=True)
    print(f'$ {LIST_NODES}\n{wait_for_nodes()}', flush=True)


def show_diagnosis():
    ensure_fault()
    (ROOT / 'runs').mkdir(exist_ok=True)
    run(DIAGNOSE, on_screen=True)


def show_fix():
    ensure_fault()
    run(REMOVE, on_screen=True)
    remove(RVIZ, PIPELINE)
    launch(LAUNCH, on_screen=True)
    wait_until_arm_moves()


def show_scores():
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        with tarfile.open(RESULTS / 'data.tar.xz') as archive:
            archive.extractall(folder, filter='data', members=(
                m for m in archive if not m.name.startswith('recordings/')))
        answers = hard_answers(folder / 'local')
        scores = score(folder)

    print('H1: /arm_controller stamps the joint states 2 s late')
    print('The answers saved in its first scored trial:\n')
    print_indented(answers)
    print('\nScenarios right, 5 trials each:\n')
    print_indented(scores)


SHOTS = {'1': show_healthy, '2': show_fault, '3': show_diagnosis, '4': show_fix,
         '5': show_scores}


def hard_answers(local):
    """Return the lines that say what each variant answered, and how the scorer marked it."""
    scenarios = load_scenarios(ROOT / 'benchmark' / 'scenarios')
    trials = read_trials(RESULTS / 'trials.json', scenarios)
    recording = next(r['id'] for r in read_json(RESULTS / 'trials.json')['recordings']
                     if (r['scenario'], r['trial']) == (SCENARIO, TRIAL))
    marks = read_run('local', local / recording, trials, scenarios)
    lines = [f'{"Truth":12}{causes(scenarios[SCENARIO]["root_causes"])}', '']
    for variant in VARIANTS:
        (path,) = (local / recording / variant).glob('*/report.json')
        answer = read_json(path)['answer']
        lines.append(f'{variant:12}{causes(answer["root_causes"])}'
                     f'   {marks[SCENARIO, TRIAL, variant].mark.kind}')
        if answer['fallback_reason']:
            lines += [f'{"":12}Fell back to the rules\' answer:',
                      f'{"":12}{answer["fallback_reason"]}']
    return lines


def causes(root_causes):
    """The tool names one cause for each stale frame. Those of one node are scored as one."""
    return ', '.join(dict.fromkeys(f'{c["fault_type"]} at {c["location"]}' for c in root_causes))


def score(folder):
    """Score the whole run again. Return the scores and the result sentence, as lines."""
    result = subprocess.run(
        [sys.executable, ROOT / 'benchmark' / 'score.py', '--trials', RESULTS / 'trials.json',
         '--local', folder / 'local', '--no-manifest', folder / 'no-manifest'],
        capture_output=True, text=True)
    if result.returncode:
        raise ShotError(result.stderr.strip())
    if result.stdout != (RESULTS / 'results.md').read_text(encoding='utf-8'):
        raise ShotError('the scores differ from docs/benchmark/results/results.md')
    lines = result.stdout.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith('| Group |'))
    header, _, *groups = [[cell.strip() for cell in line.strip('|').split('|')]
                          for line in lines[start:start + 5]]
    columns = [header.index(variant) for variant in VARIANTS]
    table = [f'{"":12}' + ''.join(f'{variant:14}' for variant in VARIANTS).rstrip()]
    for group in groups:
        # The intervals are left out: they need more explanation than a shot has room for.
        cells = [group[column].partition(' (')[0] for column in columns]
        table.append(f'{group[0]:12}' + ''.join(f'{cell:14}' for cell in cells).rstrip())
    sentence = next(line for line in lines if line.startswith('> ')).removeprefix('> ')
    return [*table, '', *textwrap.wrap(sentence, WIDTH - 2)]


def print_indented(lines):
    print(textwrap.indent('\n'.join(lines), '  '))


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def ensure_fault():
    """Leave a faulty pipeline that is up as it is, or else start one without showing it."""
    if running(PIPELINE) and running(RVIZ) and REMAP in docker(
            'container', 'inspect', '-f', '{{join .Args " "}}', PIPELINE).stdout:
        return
    remove(RVIZ, PIPELINE)
    launch(LAUNCH_FAULTY)
    wait_for_nodes()


def launch(command, on_screen=False):
    run(command, on_screen)
    start_rviz()


def start_rviz():
    display = os.environ.get('DISPLAY')
    if not display:
        raise ShotError('RViz needs a screen, but DISPLAY is not set')
    # As the user, because an X server accepts its own user without a password.
    started = docker(
        'run', '-d', '--init', '--name', RVIZ, '--user', f'{os.getuid()}:{os.getgid()}',
        '--network', f'container:{PIPELINE}',
        '-e', f'DISPLAY={display}', '-v', '/tmp/.X11-unix:/tmp/.X11-unix:ro', RVIZ)
    if started.returncode:
        raise ShotError(started.stderr.strip())
    wait_until(lambda: 'OpenGl version' in logs(RVIZ), RVIZ)


def wait_until_arm_moves():
    wait_until(lambda: 'starting to pick and place' in logs(PIPELINE), PIPELINE)


def wait_for_nodes():
    """Return the first list of exactly the five nodes. One try can miss some."""
    listed = ''

    def complete():
        nonlocal listed
        listed = run(LIST_NODES)
        return set(listed.split()) == NODES

    wait_until(complete, PIPELINE)
    return listed


def wait_until(ready, container):
    deadline = time.monotonic() + READY_S
    while not ready():
        if not running(container) or time.monotonic() > deadline:
            raise ShotError(f'{container} did not come up:\n{logs(container)[-2000:]}')
        time.sleep(0.3)


def run(command, on_screen=False):
    """Run a shell command and return its output. On screen, show both, the output as it comes."""
    if on_screen:
        print(f'$ {command}', flush=True)
    process = subprocess.Popen(command, shell=True, cwd=ROOT, text=True, bufsize=1,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    output = []
    with process:
        for line in process.stdout:
            output.append(line)
            if on_screen:
                print(line, end='', flush=True)
    output = ''.join(output)
    if process.returncode:
        raise ShotError('the command failed' if on_screen else output.strip())
    if on_screen:
        print()
    return output


def remove(*containers):
    for container in containers:
        docker('rm', '-f', container)
        deadline = time.monotonic() + REMOVED_S
        # With --rm, Docker may still be removing it.
        while docker('container', 'inspect', container).returncode == 0:
            if time.monotonic() > deadline:
                raise ShotError(f'cannot remove the container {container}')
            time.sleep(0.2)


def running(container):
    return docker('container', 'inspect', '-f', '{{.State.Running}}',
                  container).stdout.strip() == 'true'


def logs(container):
    result = docker('logs', container)
    return result.stdout + result.stderr


def docker(*command):
    try:
        return subprocess.run(['docker', *command], capture_output=True, text=True)
    except FileNotFoundError as error:
        raise ShotError('docker is not installed') from error


def clear_screen():
    if sys.stdout.isatty():
        print('\033[H\033[2J\033[3J', end='', flush=True)


if __name__ == '__main__':
    sys.exit(main())
