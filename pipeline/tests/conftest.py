import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml

IMAGE = os.environ.get('PIPELINE_IMAGE', 'demo-pipeline')
# Lets whoever runs these tests find the containers if they are killed.
LABEL = os.environ.get('CONTAINER_LABEL', 'pipeline-test')
MANIFEST = yaml.safe_load(Path(__file__).parents[1].joinpath('manifest.yaml').read_text())
LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']


class Pipeline:
    """One running pipeline container, inspected only with ROS tools."""

    def __init__(self, *launch_args):
        self.name = f'pipeline-test-{uuid.uuid4().hex[:8]}'
        command = LAUNCH + list(launch_args) if launch_args else []
        # No network: containers on Docker's default bridge would discover each other.
        subprocess.run(
            ['docker', 'run', '-d', '--init', '--name', self.name, '--label', LABEL,
             '--network', 'none', IMAGE] + command,
            check=True, stdout=subprocess.DEVNULL)

    def _exec(self, *command, stdin=None):
        return subprocess.run(
            ['docker', 'exec', '-i', self.name, '/ros_entrypoint.sh', *command],
            input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=60)

    def ros(self, *command, stdin=None):
        result = self._exec(*command, stdin=stdin)
        assert result.returncode == 0, f'{command}: {result.stderr}\n{self.logs()}'
        return result.stdout

    def ask(self, *command, until):
        """
        Repeat a `ros2` query until its answer holds all of these texts, and return the answer.

        Each query discovers the system anew, and may not find all of it in its 2 s.
        """
        deadline = time.monotonic() + 30
        while True:
            result = self._exec('ros2', *command, '--no-daemon', '--spin-time', '2')
            if result.returncode == 0 and all(text in result.stdout for text in until):
                return result.stdout
            assert time.monotonic() < deadline, (
                f'{command} never gave {until}: {result.stdout}{result.stderr}\n{self.logs()}')

    def observe(self, seconds):
        script = Path(__file__).with_name('observe.py').read_text()
        return json.loads(self.ros('python3', '-', str(seconds), stdin=script))

    def nodes(self):
        """Return all running nodes, once those in the manifest are among them."""
        return sorted(self.ask('node', 'list', until=MANIFEST['nodes']).split())

    def logs(self):
        return subprocess.run(
            ['docker', 'logs', self.name], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            universal_newlines=True).stdout

    def remove(self):
        subprocess.run(['docker', 'rm', '-f', self.name], stdout=subprocess.DEVNULL)


@pytest.fixture(scope='module')
def launch():
    started = []

    def start(*launch_args):
        pipeline = Pipeline(*launch_args)
        started.append(pipeline)
        pipeline.nodes()
        return pipeline

    yield start
    for pipeline in started:
        pipeline.remove()
