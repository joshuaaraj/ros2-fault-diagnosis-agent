import json
import os
import subprocess
import time
import uuid
from pathlib import Path

import pytest
import yaml

IMAGE = os.environ.get('PIPELINE_IMAGE', 'demo-pipeline')
MANIFEST = yaml.safe_load(Path(__file__).parents[1].joinpath('manifest.yaml').read_text())
LAUNCH = ['ros2', 'launch', 'demo_pipeline', 'pipeline.launch.py']


class Pipeline:
    """One running pipeline container, inspected only with ROS tools."""

    def __init__(self, *launch_args):
        self.name = f'pipeline-test-{uuid.uuid4().hex[:8]}'
        command = LAUNCH + list(launch_args) if launch_args else []
        # No network: containers on Docker's default bridge would discover each other.
        subprocess.run(
            ['docker', 'run', '-d', '--init', '--name', self.name, '--network', 'none', IMAGE]
            + command,
            check=True, stdout=subprocess.DEVNULL)

    def ros(self, *command, stdin=None):
        result = subprocess.run(
            ['docker', 'exec', '-i', self.name, '/ros_entrypoint.sh', *command],
            input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            universal_newlines=True, timeout=60)
        assert result.returncode == 0, f'{command}: {result.stderr}\n{self.logs()}'
        return result.stdout

    def nodes(self):
        return sorted(self.ros('ros2', 'node', 'list', '--no-daemon', '--spin-time', '2').split())

    def topic_info(self, topic):
        return self.ros(
            'ros2', 'topic', 'info', '-v', '--no-daemon', '--spin-time', '2', topic)

    def observe(self, seconds):
        script = Path(__file__).with_name('observe.py').read_text()
        return json.loads(self.ros('python3', '-', str(seconds), stdin=script))

    def wait_until_up(self):
        deadline = time.monotonic() + 30
        while not set(MANIFEST['nodes']) <= set(self.nodes()):
            assert time.monotonic() < deadline, f'nodes did not start:\n{self.logs()}'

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
        pipeline.wait_until_up()
        return pipeline

    yield start
    for pipeline in started:
        pipeline.remove()
