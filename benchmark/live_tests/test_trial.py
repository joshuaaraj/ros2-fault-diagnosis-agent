"""
One real trial of an injected fault, in Docker. It takes about two minutes.

Needs the images `demo-pipeline` and `fault-diagnosis`. PIPELINE_IMAGE and TOOL_IMAGE can name
others.
"""
import json
import os
import re
import subprocess
import uuid

import pytest

from run_trial import main

# Before a diagnosis, save everything that the diagnoser could learn from its container: its
# mounts, environment and name, and all files that aren't part of the ROS image.
SPY = r"""FROM {image}
RUN printf '%s\n' '#!/bin/bash' \
  'if [ "$1" = diagnose ]; then' \
  '  (cat /proc/self/mountinfo; env; hostname; find /work /opt/fault-diagnosis /tmp /root /home;' \
  '   find /work /opt/fault-diagnosis -type f -not -name "*.pyc" -exec cat {{}} +) > /seen' \
  'fi' \
  '/ros_entrypoint.sh python3 -m fault_diagnosis "$@"' 'code=$?' \
  'if [ -e /seen ]; then cp /seen runs/diagnoses/seen; fi' \
  'exit $code' > /spy && chmod +x /spy
ENTRYPOINT ["/spy"]
"""


@pytest.fixture
def spying_tool(monkeypatch):
    image = f'spying-tool-{uuid.uuid4().hex[:8]}'
    original = os.environ.get('TOOL_IMAGE', 'fault-diagnosis')
    subprocess.run(['docker', 'build', '-q', '-t', image, '-'],
                   input=SPY.format(image=original), text=True, check=True)
    monkeypatch.setenv('TOOL_IMAGE', image)
    yield
    subprocess.run(['docker', 'rmi', '-f', image], check=True)


def test_a_killed_camera_is_injected_recorded_and_scored_without_a_leak(
        spying_tool, tmp_path, capsys):
    out = tmp_path / 'B5'  # a folder that a careless mount would reveal
    code = main(['B5', '--out', str(out)])
    printed, err = capsys.readouterr()
    assert code == 0, err
    # Whether the rules are right is a result, not a condition.
    assert 'B5 trial 1, rules-only: ' in printed

    (entry,) = json.loads((out / 'trials.json').read_text())['recordings']
    recording = json.loads((out / 'recordings' / f'{entry["id"]}.json').read_text())
    assert '/camera_driver' not in recording['nodes']

    seen = (out / 'diagnoses' / entry['id'] / 'seen').read_text()
    assert '/work/recording.json' in seen and 'camera_optical_frame' in seen
    assert re.findall(r'\b[BHN]\d+\b|scenario|benchmark|root_causes:', seen) == []
    assert entry['id'] not in seen
