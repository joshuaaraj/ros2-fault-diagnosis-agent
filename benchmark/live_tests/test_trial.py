"""
Real trials of injected faults, in Docker. Each takes about two minutes.

Needs the images `demo-pipeline` and `fault-diagnosis`. PIPELINE_IMAGE and TOOL_IMAGE can name
others.
"""
import json
import os
import re
import subprocess
import uuid

import pytest

from harness.lab import KEY_VARIABLE, Diagnoser, Lab, LabError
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


def test_a_hung_camera_is_still_listed_when_it_is_recorded(tmp_path, capsys):
    """Also covers what only a faulty executable needs: its image, and the wait for the fault."""
    code = main(['H8', '--out', str(tmp_path), '--no-diagnosis'])
    assert code == 0, capsys.readouterr().err
    (saved,) = (tmp_path / 'recordings').iterdir()
    recording = json.loads(saved.read_text())
    assert '/camera_driver' in recording['nodes']
    assert recording['responding']['/camera_driver'] is False
    assert recording['topics']['/camera/image']['messages'] == []


def test_the_image_for_the_reference_model_has_what_it_needs(monkeypatch, tmp_path):
    """Without a key, nothing is sent. A missing package would be another error."""
    lab = Lab(os.environ.get('PIPELINE_IMAGE', 'demo-pipeline'),
              os.environ.get('TOOL_IMAGE', 'fault-diagnosis'))
    monkeypatch.setattr('harness.lab._get_json', lambda *_: None)
    monkeypatch.setenv(KEY_VARIABLE, 'none')
    lab.prepare_reference_model('claude-opus-5-6')
    monkeypatch.delenv(KEY_VARIABLE)
    with pytest.raises(LabError, match='needs an API key'):
        lab.diagnose(b'{}', tmp_path / 'saved',
                     Diagnoser('LLM-only', 'claude-opus-5-6', effort='high', max_dollars=2))


def test_the_versions_of_the_images_and_prompts_are_read():
    lab = Lab(os.environ.get('PIPELINE_IMAGE', 'demo-pipeline'),
              os.environ.get('TOOL_IMAGE', 'fault-diagnosis'))
    assert len(lab.prompt_version()['prompts']) == 64
    assert lab.code_versions() == lab.code_versions()

    old = subprocess.run(
        ['docker', 'build', '-q', '-'], check=True, text=True, stdout=subprocess.PIPE,
        input=f'FROM {lab.tool_image}\nRUN echo >> /opt/fault-diagnosis/fault_diagnosis/prompt.py'
        ).stdout.strip()
    try:
        with pytest.raises(LabError, match='not built from the current code'):
            Lab(lab.pipeline_image, old).prompt_version()
    finally:
        subprocess.run(['docker', 'rmi', '-f', old], check=True)
