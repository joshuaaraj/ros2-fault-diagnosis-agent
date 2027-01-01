"""A virtual screen in a container, and what RViz draws on it. RViz opens at its top left."""
import socket
import struct
import subprocess
import time

from shot import RVIZ, ShotError, docker, logs, remove

CONTAINER = 'film-screen'
DISPLAY = ':99'
SOCKET = '/tmp/.X11-unix/X99'
RVIZ_WIDTH, RVIZ_HEIGHT = 800, 900
# Without RViz's menu, status bar and borders.
LEFT, TOP, RIGHT, BOTTOM = 30, 80, RVIZ_WIDTH - 30, RVIZ_HEIGHT - 50


def start(width=RVIZ_WIDTH, height=RVIZ_HEIGHT):
    remove(CONTAINER)
    started = docker(
        'run', '-d', '--rm', '--init', '--name', CONTAINER, '--network', 'none',
        '-v', '/tmp/.X11-unix:/tmp/.X11-unix', 'film-rviz',
        'Xvfb', DISPLAY, '-ac', '-noreset',
        '-screen', '0', f'{width}x{height}x24', '-fbdir', '/tmp')
    if started.returncode:
        raise ShotError(started.stderr.strip())
    deadline = time.monotonic() + 20
    while not listening():
        if time.monotonic() > deadline:
            raise ShotError('the virtual screen did not start')
        time.sleep(0.2)


def listening():
    with socket.socket(socket.AF_UNIX) as client:
        try:
            client.connect(SOCKET)
        except OSError:  # the socket is missing, or left over from an earlier screen
            return False
    return True


def stop():
    docker('stop', CONTAINER)  # not killed, so that it removes its socket


def run(*command):
    """Run a command beside the screen, and return its output as bytes."""
    result = subprocess.run(['docker', 'exec', '-e', f'DISPLAY={DISPLAY}', CONTAINER, *command],
                            capture_output=True)
    if result.returncode:
        raise ShotError(result.stderr.decode().strip())
    return result.stdout


def drawing():
    """Return the pixels that RViz draws."""
    dump = run('cat', '/tmp/Xvfb_screen0')
    header = struct.unpack('>25I', dump[:100])  # the XWD format
    start, bytes_per_line = header[0] + 12 * header[19], header[12]
    rows = (dump[start + y * bytes_per_line:][:4 * RIGHT] for y in range(TOP, BOTTOM))
    return b''.join(row[4 * LEFT:] for row in rows)


def shows_arm(pixels):
    """The arm is white, on a dark table."""
    return sum(blue > 180 for blue in pixels[::4]) > 5000


def drawings():
    """Return 3 drawings, 1.5 s apart. A healthy arm never pauses for more than 0.5 s."""
    deadline = time.monotonic() + 30
    while not shows_arm(drawing()):
        if time.monotonic() > deadline:
            raise ShotError(f'RViz never drew the arm:\n{logs(RVIZ)}')
        time.sleep(0.2)
    time.sleep(2)  # until all of its parts are drawn
    found = [drawing()]
    for _ in range(2):
        time.sleep(1.5)
        found.append(drawing())
    return found


def check_arm(moving):
    """Stop unless the arm is drawn, and moves or stands still as it should."""
    # RViz can still be drawing the arm's parts, which looks like moving. A healthy arm never
    # passes for a still one, however often it is checked.
    deadline = time.monotonic() + (0 if moving else 30)
    while True:
        seen = drawings()
        if all(map(shows_arm, seen)) and len(set(seen)) == (len(seen) if moving else 1):
            return
        if time.monotonic() > deadline:
            raise ShotError(f'the arm should {"move" if moving else "stand still"}, but does not')
