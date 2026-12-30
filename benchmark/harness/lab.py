"""Runs the pipeline, the recorder and the diagnoser in Docker, and knows their versions."""
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple, Optional

import yaml

from harness.injection import EXTRA_NODES, FAULTY_EXECUTABLES

ROOT = Path(__file__).parents[2]
BENCHMARK = ROOT / 'benchmark'
MANIFEST = ROOT / 'pipeline' / 'manifest.yaml'
NODES = frozenset(yaml.safe_load(MANIFEST.read_text(encoding='utf-8'))['nodes'])

LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']

START_S = 30
HEALTHY_CHECK_S = 600  # normally about 40
BUILD_S = 600
DIAGNOSIS_S = 420  # more than the 5 minutes that the tool gives an LLM
SETTLE_S = 30  # from the fault to the recording
WINDOW_S = 15

# The pipeline's own tests of a healthy launch. They start and remove their own container.
HEALTHY_TESTS = [f'test_pipeline.py::{name}' for name in (
    'test_healthy_pipeline_matches_its_manifest', 'test_cycle_count_keeps_rising')]

OLLAMA_URL = 'http://localhost:11434'
ANTHROPIC_URL = 'https://api.anthropic.com'
KEY_VARIABLE = 'ANTHROPIC_API_KEY'
REFERENCE_MODELS = ('claude-opus-5-6', 'claude-sonnet-5-6')
EFFORTS = ('high', 'medium')

# Marks a container with the run that started it.
LABEL = 'fault-diagnosis-benchmark'
# What decides a result, besides the images and the manifest.
CODE = [*(BENCHMARK / name for name in (
            'run_all.py', 'harness', 'scorer', 'scenarios', 'nodes', 'faulty', 'reference')),
        ROOT / 'pipeline' / 'tests']
TOOL_CODE = ROOT / 'tool' / 'fault_diagnosis'
PROMPT_FILES = ('prompt.py', 'lookups.py', 'submission.py', 'investigation.py')


class LabError(Exception):
    """Docker or the tool can't be used, so a retry is no help."""


class TrialFailure(Exception):
    """This trial can't be used, but another may work."""


class Observed(NamedTuple):
    recording: bytes
    processes: frozenset  # names of those still running after the recording

    def read(self):
        return json.loads(self.recording)


class Diagnoser(NamedTuple):
    variant: str = 'rules-only'
    model: Optional[str] = None  # one of REFERENCE_MODELS, or a local one
    seed: Optional[int] = None
    effort: Optional[str] = None
    max_dollars: Optional[float] = None
    manifest: bool = True

    @property
    def hosted(self):
        return self.model in REFERENCE_MODELS

    def options(self):
        given = {'--manifest': 'manifest.yaml' if self.manifest else None,
                 '--variant': self.variant, '--model': self.model, '--seed': self.seed,
                 '--effort': self.effort, '--max-dollars': self.max_dollars}
        return [text for option, value in given.items() if value is not None
                for text in (option, str(value))]


class Lab:
    def __init__(self, pipeline_image, tool_image):
        self.pipeline_image, self.tool_image = pipeline_image, tool_image
        self._label = f'{LABEL}=single-trial'
        self._reference_image = None

    def check_images(self):
        for image in (self.pipeline_image, self.tool_image):
            _image_id(image)

    def take_over(self, run_id):
        """Remove the containers that this run left behind when it was killed."""
        self._label = f'{LABEL}={run_id}'
        self._remove_leftovers()

    def _remove_leftovers(self):
        listed = _docker('ps', '-aq', '--filter', f'label={self._label}')
        if listed.returncode:
            raise LabError(f'cannot list the containers: {listed.stderr.strip()}')
        for container in listed.stdout.split():
            _remove(container)

    def code_versions(self):
        return {
            'pipeline_image': _image_id(self.pipeline_image),
            'tool_image': _image_id(self.tool_image),
            'benchmark_code': _hash_files(CODE),
            'manifest': hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),
        }

    def prompt_version(self):
        """Return the version of the prompts in the tool's image, which must be up to date."""
        listed = _docker('run', '--rm', '--network', 'none', '--entrypoint', 'sh',
                         self.tool_image, '-c',
                         'cd /opt/fault-diagnosis/fault_diagnosis && sha256sum *.py')
        if listed.returncode:
            raise LabError(f'cannot read the code in {self.tool_image}: {listed.stderr.strip()}')
        built = {name: sha256 for sha256, name in map(str.split, listed.stdout.splitlines())}
        if built != {path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                     for path in TOOL_CODE.glob('*.py')}:
            raise LabError(f'the image {self.tool_image} was not built from the current code; '
                           f'build it again with "docker build -t {self.tool_image} tool"')
        prompts = ''.join(built[name] for name in PROMPT_FILES)
        return {'prompts': hashlib.sha256(prompts.encode()).hexdigest()}

    def local_model(self, name):
        """Return the versions of a local model and of its server."""
        models = _get_json(f'{OLLAMA_URL}/api/tags')['models']
        build = next((m['digest'] for m in models if m['name'] == name), None)
        if build is None:
            raise LabError(f'Ollama has no model {name}; get it with "ollama pull {name}"')
        return {'local_model': name, 'local_model_build': build,
                'ollama': _get_json(f'{OLLAMA_URL}/api/version')['version']}

    def prepare_reference_model(self, name):
        """
        Return the version of the image that reaches the reference model.

        It is built and the key is tried now, for free, as each failed diagnosis would count.
        """
        key = os.environ.get(KEY_VARIABLE, '').strip()
        if not key:
            raise LabError(f'the reference model needs an API key in {KEY_VARIABLE}; to leave it '
                           'out, use --skip reference')
        _get_json(f'{ANTHROPIC_URL}/v1/models/{name}',
                  {'x-api-key': key, 'anthropic-version': '2026-10-21'})
        self._reference_image = _build(BENCHMARK / 'reference', TOOL_IMAGE=self.tool_image)
        return {'reference_image': self._reference_image}

    def commit(self):
        """Return the Git commit of the code, for people. The hashes decide what is the same."""
        described = subprocess.run(
            ['git', 'describe', '--always', '--abbrev=40', '--dirty', '--exclude=*'],
            cwd=ROOT, capture_output=True, text=True)
        return described.stdout.strip() or None

    def check_healthy_pipeline(self):
        """Launch a healthy pipeline, compare it with its manifest, and remove it."""
        try:
            result = subprocess.run(
                [sys.executable, '-m', 'pytest', '-q', '-p', 'no:cacheprovider', *HEALTHY_TESTS],
                cwd=ROOT / 'pipeline' / 'tests', capture_output=True, text=True,
                timeout=HEALTHY_CHECK_S,
                # The width keeps pytest from cutting off the reasons.
                env={**os.environ, 'PIPELINE_IMAGE': self.pipeline_image, 'COLUMNS': '300',
                     'CONTAINER_LABEL': self._label})
        except subprocess.TimeoutExpired as error:
            self._remove_leftovers()
            raise TrialFailure(f'it took over {HEALTHY_CHECK_S} s') from error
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
            started = _docker('run', '-d', '--init', '--name', name,
                              '--label', self._label, '--network', 'none',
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
        return _build(FAULTY_EXECUTABLES, PIPELINE_IMAGE=self.pipeline_image,
                      FAULTY=faulty_executable)

    def _record(self, pipeline):
        with tempfile.TemporaryDirectory() as folder:
            self._run_tool(
                ['--network', f'container:{pipeline}', '--ipc', f'container:{pipeline}',
                 '-v', f'{folder}:/work/runs'],
                ['record', '--window', str(WINDOW_S)], TrialFailure)
            (saved,) = Path(folder).glob('recordings/*.json')
            return saved.read_bytes()

    def diagnose(self, recording, folder, diagnoser=Diagnoser()):
        """
        Diagnose a recording, and save the reports in a new folder.

        The container sees only copies. A mount shows its path on the host, which could name the
        scenario or the benchmark. Only a diagnoser with an LLM gets a network, to reach it.
        """
        network, image = ['--network', 'none'], self.tool_image
        if diagnoser.hosted:
            network = ['--network', 'bridge', '-e', KEY_VARIABLE]
            image = self._reference_image
        elif diagnoser.model:
            network = ['--network', 'host']  # Ollama listens only on this machine
        with tempfile.TemporaryDirectory() as shared:
            shared = Path(shared)
            (shared / 'recording.json').write_bytes(recording)
            manifest = []
            if diagnoser.manifest:
                shutil.copyfile(MANIFEST, shared / 'manifest.yaml')
                manifest = ['-v', f'{shared}/manifest.yaml:/work/manifest.yaml:ro']
            (shared / 'runs').mkdir()
            self._run_tool(
                [*network, *manifest,
                 '-v', f'{shared}/recording.json:/work/recording.json:ro',
                 '-v', f'{shared}/runs:/work/runs'],
                ['diagnose', 'recording.json', *diagnoser.options()], LabError, image,
                DIAGNOSIS_S)
            shutil.copytree(shared / 'runs' / 'diagnoses', folder)

    def _run_tool(self, options, command, failure, image=None, timeout_s=120):
        name = f'tool-{uuid.uuid4().hex[:8]}'
        try:
            result = _docker('run', '--rm', '--init', '--name', name, '--label', self._label,
                             *options, image or self.tool_image, *command, timeout_s=timeout_s)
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


def _build(folder, **arguments):
    """Return the ID of an image. Built each time, so it can't be out of date. Docker caches it."""
    given = [text for name, value in arguments.items()
             for text in ('--build-arg', f'{name}={value}')]
    what = ', '.join([folder.name, *arguments.values()])
    try:
        built = _docker('build', '-q', *given, str(folder), timeout_s=BUILD_S)
    except TrialFailure as failure:  # it says nothing about the scenario
        raise LabError(f'cannot build {what}: {failure}') from failure
    if built.returncode:
        raise LabError(f'cannot build {what}: {built.stderr.strip()}')
    return built.stdout.strip()


def _image_id(image):
    result = _docker('image', 'inspect', '-f', '{{.Id}}', image)
    if result.returncode:
        raise LabError(f'cannot use the image {image}: {result.stderr.strip()}')
    return result.stdout.strip()


def _hash_files(paths):
    """Hash the names and contents of files, and of all files in folders."""
    files = sorted(file for path in paths for file in ([path] if path.is_file() else
                                                       path.rglob('*'))
                   if file.is_file() and not {'__pycache__', '.pytest_cache'} & {*file.parts})
    total = hashlib.sha256()
    for file in files:
        total.update(f'{file.relative_to(ROOT)} '.encode())
        total.update(hashlib.sha256(file.read_bytes()).digest())
    return total.hexdigest()


def _get_json(url, headers={}):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                    timeout=10) as response:
            return json.load(response)
    except (OSError, ValueError) as error:  # an HTTP error is an OSError
        raise LabError(f'{url} does not work: {error}') from error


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
