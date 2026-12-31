"""
Play the live shots in Docker, with RViz on a virtual screen, and look at its pixels.

Needs the images `demo-pipeline`, `fault-diagnosis` and `film-rviz`. Any container that is called
`demo-pipeline`, `film-rviz` or `film-screen` is replaced, as it is when filming.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / 'film'))

import screen as virtual_screen  # noqa: E402

FAULTY_REMAP = 'object_detector_args:="-r /camera/image:=/camera/image_raw"'
NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']


def play(shot):
    result = subprocess.run([sys.executable, ROOT / 'film' / 'shot.py', shot],
                            env={**os.environ, 'DISPLAY': virtual_screen.DISPLAY},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    # What is filmed must not show who filmed it.
    assert str(Path.home()) not in result.stdout
    return result.stdout


@pytest.fixture(scope='module', autouse=True)
def screen():
    virtual_screen.start()
    yield
    play('stop')
    virtual_screen.stop()


def assert_blames_only_the_detector(printed):
    assert ('Diagnosed: /object_detector has a wrong remap of /camera/image (suspected).'
            in printed)
    assert 'Checks: 4 failed' in printed
    (saved,) = re.findall(r'Saved (runs/diagnoses/\S+)', printed)
    causes = json.loads((ROOT / saved).read_text())['answer']['root_causes']
    assert [(c['fault_type'], c['location']) for c in causes] == [
        ('wrong_remap', '/object_detector')]


def test_every_live_shot_and_a_retake():
    assert FAULTY_REMAP not in play('1')
    virtual_screen.check_arm(moving=True)

    printed = play('2')
    assert FAULTY_REMAP in printed
    assert re.findall(r'^/\S+$', printed, re.MULTILINE) == NODES
    virtual_screen.check_arm(moving=False)

    assert_blames_only_the_detector(play('3'))
    virtual_screen.check_arm(moving=False)

    assert FAULTY_REMAP not in play('4')
    virtual_screen.check_arm(moving=True)

    # Out of order: the pipeline is healthy now, and shot 3 has to bring the fault back.
    assert_blames_only_the_detector(play('3'))
    virtual_screen.check_arm(moving=False)
