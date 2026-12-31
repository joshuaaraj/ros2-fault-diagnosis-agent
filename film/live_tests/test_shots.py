"""
Play the live shots in Docker, with RViz on a virtual screen, and look at its pixels.

Needs the images `demo-pipeline`, `fault-diagnosis` and `film-rviz`. Any container that is called
`demo-pipeline` or `film-rviz` is replaced, as it is when filming.
"""
import json
import os
import re
import struct
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
SCREEN = 'film-test-screen'
DISPLAY = ':99'
FAULTY_REMAP = 'object_detector_args:="-r /camera/image:=/camera/image_raw"'
NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']


def play(shot):
    result = subprocess.run([sys.executable, ROOT / 'film' / 'shot.py', shot],
                            env={**os.environ, 'DISPLAY': DISPLAY}, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    # What is filmed must not show who filmed it.
    assert str(Path.home()) not in result.stdout
    return result.stdout


@pytest.fixture(scope='module', autouse=True)
def screen():
    subprocess.run(['docker', 'rm', '-f', SCREEN], capture_output=True)
    subprocess.run(
        ['docker', 'run', '-d', '--rm', '--init', '--name', SCREEN, '--network', 'none',
         '-v', '/tmp/.X11-unix:/tmp/.X11-unix', 'film-rviz',
         'Xvfb', DISPLAY, '-ac', '-screen', '0', '800x900x24', '-fbdir', '/tmp'],
        check=True, capture_output=True)
    deadline = time.monotonic() + 20
    while not Path('/tmp/.X11-unix/X99').exists():
        assert time.monotonic() < deadline, 'the virtual screen did not start'
        time.sleep(0.2)
    yield
    play('stop')
    subprocess.run(['docker', 'stop', SCREEN], check=True, capture_output=True)


def drawing():
    """Return the pixels that RViz draws, without its menu, status bar and borders."""
    dump = subprocess.run(['docker', 'exec', SCREEN, 'cat', '/tmp/Xvfb_screen0'],
                          check=True, capture_output=True).stdout
    header = struct.unpack('>25I', dump[:100])  # the XWD format
    start, height, bytes_per_line = header[0] + 12 * header[19], header[5], header[12]
    rows = (dump[start + y * bytes_per_line:][:bytes_per_line] for y in range(80, height - 50))
    return b''.join(row[4 * 30:-4 * 30] for row in rows)


def shows_arm(pixels):
    """The arm is white, on a dark table."""
    return sum(blue > 180 for blue in pixels[::4]) > 5000


def rviz_logs():
    return subprocess.run(['docker', 'logs', 'film-rviz'], stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True).stdout


def drawings():
    """Return 3 drawings, 1.5 s apart. A healthy arm never pauses for more than 0.5 s."""
    deadline = time.monotonic() + 30
    while not shows_arm(drawing()):
        assert time.monotonic() < deadline, f'RViz never drew the arm:\n{rviz_logs()}'
        time.sleep(0.2)
    time.sleep(2)  # until all of its parts are drawn
    found = [drawing()]
    for _ in range(2):
        time.sleep(1.5)
        found.append(drawing())
    return found


def assert_moving():
    seen = drawings()
    assert all(map(shows_arm, seen))
    assert len(set(seen)) == len(seen)


def assert_parked():
    seen = drawings()
    assert shows_arm(seen[0])
    assert len(set(seen)) == 1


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
    assert_moving()

    printed = play('2')
    assert FAULTY_REMAP in printed
    assert re.findall(r'^/\S+$', printed, re.MULTILINE) == NODES
    assert_parked()

    assert_blames_only_the_detector(play('3'))
    assert_parked()

    assert FAULTY_REMAP not in play('4')
    assert_moving()

    # Out of order: the pipeline is healthy now, and shot 3 has to bring the fault back.
    assert_blames_only_the_detector(play('3'))
    assert_parked()
