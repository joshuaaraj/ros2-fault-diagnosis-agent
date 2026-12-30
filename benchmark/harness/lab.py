"""Runs the pipeline, the recorder and the diagnoser in Docker."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import yaml

from harness.injection import EXTRA_NODES, FAULTY_EXECUTABLES

ROOT = Path(__file__).parents[2]
MANIFEST = ROOT / 'pipeline' / 'manifest.yaml'
NODES = frozenset(yaml.safe_load(MANIFEST.read_text(encoding='utf-8'))['nodes'])

LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']

START_S = 30
BUILD_S = 600
SETTLE_S = 30  # from the fault to the recording
WINDOW_S = 15

# The pipeline's own tests of a healthy launch. They start and remove their own container.
HEALTHY_TESTS = [f'test_pipeline.py::{name}' for name in (
    'test_healthy_pipeline_matches_its_manifest', 'test_cycle_count_keeps_rising')]


class LabError(Exception):
    """Docker or the tool can't be used, so a retry is no help."""


class TrialFailure(Exception):
    """This trial can't be used, but another may work."""


class Observed(NamedTuple):
    recording: bytes
    processes: frozenset  # names of those still running after the recording

    def read(self):
        return json.loads(self.recording)


class Lab:
    def __init__(self, pipeline_image, tool_image):
        self.pipeline_image, self.tool_image = pipeline_image, tool_image

    def check_images(self):
        for image in (self.pipeline_image, self.tool_image):
            result = _docker('image', 'inspect', image)
            if result.returncode:
                raise LabError(f'cannot use the image {image}: {result.stderr.strip()}')

    def check_healthy_pipeline(self):
        """Launch a healthy pipeline, compare it with its manifest, and remove it."""
        result = subprocess.run(
            [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *HEALTHY_TESTS],
            cwd=ROOT / 'pipeline' / 'tests', capture_output=True, text=True,
            # The width keeps pytest from cutting off the reasons.
            env={**os.environ, 'PIPELINE_IMAGE': self.pipeline_image, 'COLUMNS': '300'})
        if result.returncode == 1:
            raise TrialFailure('; '.join(
                line for line in result.stdout.splitlines()
                if line.startswith(('FAILED', 'ERROR'))) or 'its tests failed')
        if result.returncode:
            raise LabError(f'the healthy check did not run:\n{result.stdout}{result.stderr}')

    def observe(self, injection):
        """Launch a pipeline with an injection, wait, record and stop it."""
        with self._pipeline(injection) as name:
            _wait_for_nodes(name, injection.nodes(NODES))
            if injection.kill and _docker('exec', name, 'pkill', '-9', injection.kill).returncode:
                raise TrialFailure(f'there was no {injection.kill} to kill')
            if injection.wait_for_file:
                _wait_for_file(name, injection.wait_for_file)
            time.sleep(SETTLE_S)
            recording = self._record(name)
            return Observed(recording, _running(name))

    @contextmanager
    def _pipeline(self, injection):
        image = self._image(injection.faulty_executable)
        name = f'pipeline-{uuid.uuid4().hex[:8]}'
        extra = injection.extra_node
        mount = ['-v', f'{EXTRA_NODES / extra}.py:/{extra}:ro'] if extra else []
        try:
            # Its network and shared memory are its own, until the recorder joins them.
            started = _docker('run', '-d', '--init', '--name', name, '--network', 'none',
                              '--ipc', 'shareable', *mount, image,
                              *LAUNCH, *injection.launch_arguments())
            if not started.returncode and extra:
                started = _docker('exec', '-d', name, '/ros_entrypoint.sh', 'python3',
                                  f'/{extra}')
            if started.returncode:
                raise TrialFailure(f'the pipeline did not start: {started.stderr.strip()}')
            yield name
        finally:
            _remove(name)

    def _image(self, faulty_executable):
        """Return the pipeline's image, or one with this executable instead of the normal one."""
        if not faulty_executable:
            return self.pipeline_image
        # Built each time, so that it can't be older than the pipeline. Docker caches it.
        try:
            built = _docker('build', '-q', '--build-arg', f'PIPELINE_IMAGE={self.pipeline_image}',
                            '--build-arg', f'FAULTY={faulty_executable}', str(FAULTY_EXECUTABLES),
                            timeout_s=BUILD_S)
        except TrialFailure as failure:  # it says nothing about the scenario
            raise LabError(f'cannot build {faulty_executable}: {failure}') from failure
        if built.returncode:
            raise LabError(f'cannot build {faulty_executable}: {built.stderr.strip()}')
        return built.stdout.strip()

    def _record(self, pipeline):
        with tempfile.TemporaryDirectory() as folder:
            self._run_tool(
                ['--network', f'container:{pipeline}', '--ipc', f'container:{pipeline}',
                 '-v', f'{folder}:/work/runs'],
                ['record', '--window', str(WINDOW_S)], TrialFailure)
            (saved,) = Path(folder).glob('recordings/*.json')
            return saved.read_bytes()

    def diagnose(self, recording, folder):
        """
        Diagnose a recording, and save the reports in a new folder.

        The container sees only copies. A mount shows its path on the host, which could name the
        scenario or the benchmark.
        """
        with tempfile.TemporaryDirectory() as shared:
            shared = Path(shared)
            (shared / 'recording.json').write_bytes(recording)
            shutil.copyfile(MANIFEST, shared / 'manifest.yaml')
            (shared / 'runs').mkdir()
            self._run_tool(
                ['--network', 'none',
                 '-v', f'{shared}/manifest.yaml:/work/manifest.yaml:ro',
                 '-v', f'{shared}/recording.json:/work/recording.json:ro',
                 '-v', f'{shared}/runs:/work/runs'],
                ['diagnose', 'recording.json', '--manifest', 'manifest.yaml'], LabError)
            shutil.copytree(shared / 'runs' / 'diagnoses', folder)

    def _run_tool(self, options, command, failure):
        name = f'tool-{uuid.uuid4().hex[:8]}'
        try:
            result = _docker('run', '--rm', '--init', '--name', name, *options,
                             self.tool_image, *command)
        finally:
            _remove(name)
        if result.returncode:
            raise failure(f'`{command[0]}` failed: {result.stderr.strip()}')


def _docker(*command, timeout_s=120):
    try:
        return subprocess.run(['docker', *command], capture_output=True, text=True,
                              timeout=timeout_s)
    except FileNotFoundError as error:
        raise LabError('docker is not installed') from error
    except subprocess.TimeoutExpired as error:
        raise TrialFailure(f'`docker {command[0]}` took over {timeout_s} s') from error


def _remove(container):
    try:
        _docker('rm', '-f', container)
    except TrialFailure as failure:
        # What the container was for is decided already, and this must not change it.
        print(f'warning: {container} may be left over: {failure}', file=sys.stderr)


def _wait_for_nodes(pipeline, nodes):
    deadline = time.monotonic() + START_S
    while True:
        listed = _docker('exec', pipeline, '/ros_entrypoint.sh', 'ros2', 'node', 'list',
                         '--no-daemon', '--spin-time', '2')
        missing = nodes - set(listed.stdout.split())
        if not missing:
            return
        if time.monotonic() > deadline:
            raise TrialFailure(f'not up after {START_S} s: {", ".join(sorted(missing))}')


def _wait_for_file(pipeline, path):
    deadline = time.monotonic() + START_S
    while _docker('exec', pipeline, 'test', '-e', path).returncode:
        if time.monotonic() > deadline:
            raise TrialFailure(f'the fault had not begun after {START_S} s: there is no {path}')
        time.sleep(0.2)


def _running(pipeline):
    """Return the name of every process that runs, seen from outside the container."""
    listed = _docker('top', pipeline, '-eo', 'pid,stat,args')
    if listed.returncode:
        raise TrialFailure(f'the pipeline stopped: {listed.stderr.strip()}')
    names = set()
    for line in listed.stdout.splitlines()[1:]:
        _, state, *command = line.split()
        if not state.startswith('Z'):
            # A Python node is the second word, after its interpreter.
            names |= {Path(word).name for word in command[:2]}
    return frozenset(names)
