#!/usr/bin/env python3
"""
Record the README's video: play every shot on a virtual screen, then cut them together.

The result is a silent GIF of about 60 seconds. No desktop is captured. It stops with an error,
and leaves the old video as it is, if a shot doesn't show what its caption says.
"""
import argparse
import getpass
import json
import math
import os
import re
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import NamedTuple

import screen
from shot import PIPELINE, REMOVE, ROOT, RVIZ, ShotError, remove

VIDEO = ROOT / 'film' / 'video.gif'
FPS = 10
LOSSLESS = '-c:v', 'libx264rgb', '-qp', '0', '-preset', 'ultrafast'

# The video is twice as large as it is shown in a README, about 840 pixels wide.
WIDTH, HEIGHT, CAPTION_HEIGHT = 1680, 1000, 100
SHOWN_HEIGHT = HEIGHT - CAPTION_HEIGHT
ARM_WIDTH = 600
SIDE_WIDTH = WIDTH - ARM_WIDTH
BACKGROUND, TEXT = '#1e2126', '#e8e8e8'  # the background is RViz's

# On the virtual screen: RViz with a terminal beside it, and below them a wide terminal.
# Both terminals show the same. The video cuts between them.
SCREEN_WIDTH = max(screen.RVIZ_WIDTH + SIDE_WIDTH, WIDTH)
SIDE = f'crop={SIDE_WIDTH}:{SHOWN_HEIGHT}:{screen.RVIZ_WIDTH}:0'
ARM = f'crop=480:720:145:100,scale={ARM_WIDTH}:{SHOWN_HEIGHT}'  # closer to the arm
WIDE = f'crop={WIDTH}:{SHOWN_HEIGHT}:0:{SHOWN_HEIGHT}'

FONT = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'
WAIT_S = 8  # how long the tool's wait may take in the video


class Clip(NamedTuple):
    name: str
    caption: str
    beside_rviz: bool
    seconds: float = None  # None: until something happens
    sped_up: bool = False


HEALTHY = Clip('healthy', 'A small pick-and-place pipeline.', True, 8)
FAULT = Clip('fault', 'One launch remap is wrong. The arm parks, but every node is up.', True, 8)
WAIT = Clip('wait', 'It watches for 15 s, and changes nothing.', True, sped_up=True)
REPORT = Clip('report', 'Four checks failed. One root cause.', False, 14)
FIX = 'A person makes the fix. The arm moves again.'
REMOVED = Clip('removed', FIX, True)
FIXED = Clip('fixed', FIX, True, 7)
ANSWERS = Clip('answers', "Does an LLM do better? Not here: cut off in this trial, "
                          "it left the rules' wrong answer.", False, 8)
SCORES = Clip('scores', 'It fixed no scenario that the rules got wrong.', False, 6)
CLIPS = HEALTHY, FAULT, WAIT, REPORT, REMOVED, FIXED, ANSWERS, SCORES


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-o', '--output', type=Path, default=VIDEO,
                        help='where to save the video (default: film/video.gif)')
    output = parser.parse_args().output
    try:
        screen.start(SCREEN_WIDTH, 2 * SHOWN_HEIGHT)
        try:
            with Terminals() as terminals:
                record(terminals)
            say('Cutting the video')
            output.write_bytes(cut())
        finally:
            remove(RVIZ, PIPELINE)
            screen.stop()
    except ShotError as error:
        print(f'error: {error}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    say(f'Saved {output}, {output.stat().st_size / 1e6:.1f} MB')
    return 0


def record(terminals):
    """Play the shots in the order of the storyboard, and film each clip."""
    say('Shot 1')
    terminals.play('1')
    screen.check_arm(moving=True)
    film(HEALTHY)

    say('Shot 2')
    terminals.play('2')
    screen.check_arm(moving=False)
    film(FAULT)

    say('Shot 3')
    terminals.clear()
    with Camera(WAIT) as camera:
        printed = terminals.play('3', before={'Diagnosed:': camera.stop})
    check_diagnosis(printed)
    time.sleep(1)  # until the terminals have drawn it
    film(REPORT)

    say('Shot 4')
    terminals.clear()
    with Camera(REMOVED) as camera:
        # The command prints the container's name once it is gone. RViz closes after that.
        terminals.play('4', before={REMOVE.split()[-1]: camera.stop})
    screen.check_arm(moving=True)
    film(FIXED)

    say('Shot 5')
    terminals.play('5')
    time.sleep(1)
    film(ANSWERS)
    film(SCORES)


class Terminals:
    """Both terminals on the virtual screen. They show what the shots print, and nothing else."""

    def __init__(self):
        self.private = getpass.getuser(), socket.gethostname(), str(Path.home())
        in_screen('xsetroot', '-solid', BACKGROUND)
        # Wide enough for the longest command, and high enough for the whole report.
        self.processes = [
            open_terminal('68x26', 25, screen.RVIZ_WIDTH, 0),
            open_terminal('96x25', 28, 0, SHOWN_HEIGHT)]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for process in self.processes:
            process.communicate()

    def play(self, shot, before=None):
        """Play a shot, and return what it prints. Call `before[start]` before such a line."""
        waiting = dict(before or {})
        self.clear()
        process = subprocess.Popen(
            [sys.executable, ROOT / 'film' / 'shot.py', shot], text=True, bufsize=1,
            env={**os.environ, 'DISPLAY': screen.DISPLAY}, stdout=subprocess.PIPE)
        printed = []
        with process:
            for line in process.stdout:
                for start in [s for s in waiting if line.startswith(s)]:
                    waiting.pop(start)()
                check_private(line, self.private)
                self.write(line)
                printed.append(line)
        if process.returncode:
            raise ShotError(f'shot {shot} failed')
        if waiting:
            raise ShotError(f'shot {shot} never printed {", ".join(waiting)}')
        return ''.join(printed)

    def clear(self):
        self.write('\033[?25l\033[H\033[2J\033[3J')  # and hide the cursor

    def write(self, text):
        for process in self.processes:
            if process.poll() is not None:
                raise ShotError('a terminal closed on the virtual screen')
            process.stdin.write(text.encode())
            process.stdin.flush()


def open_terminal(size, font_size, left, top):
    command = (f'xterm -fa "DejaVu Sans Mono:pixelsize={font_size}" -bg "{BACKGROUND}"'
               f' -fg "{TEXT}" -bw 0 -b 20 +sb -geometry {size}+{left}+{top}'
               ' -e cat /proc/$$/fd/0; exit')  # not exec, which would close that pipe
    return subprocess.Popen(
        ['docker', 'exec', '-i', '-e', f'DISPLAY={screen.DISPLAY}', screen.CONTAINER,
         'sh', '-c', command], stdin=subprocess.PIPE)


class Camera:
    """Films the virtual screen, without loss, until it is stopped."""

    def __init__(self, clip):
        limit = ['-t', str(clip.seconds)] if clip.seconds else []
        self.process = subprocess.Popen(
            ['docker', 'exec', '-i', screen.CONTAINER, 'ffmpeg', '-v', 'error', '-y',
             '-f', 'x11grab', '-draw_mouse', '0', '-framerate', str(FPS),
             '-video_size', f'{SCREEN_WIDTH}x{2 * SHOWN_HEIGHT}', '-i', screen.DISPLAY, *limit,
             *LOSSLESS, path(clip)],
            stdin=subprocess.PIPE)

    def __enter__(self):
        time.sleep(1)  # until it films
        return self

    def __exit__(self, *_):
        self.stop()

    def stop(self):
        if self.process.poll() is None:
            self.process.communicate(b'q')
        self.wait()

    def wait(self):
        if self.process.wait():
            raise ShotError('filming the virtual screen failed')


def film(clip):
    Camera(clip).wait()


def path(clip):
    return f'/tmp/{clip.name}.mkv'


def check_diagnosis(printed, root=ROOT):
    """Refuse a take that isn't what the captions say."""
    if not re.search(r'^Checks: 4 failed,', printed, re.MULTILINE):
        raise ShotError('the report does not show four failed checks; record again')
    saved = re.search(r'^Saved (runs/diagnoses/\S+)', printed, re.MULTILINE)
    if not saved:
        raise ShotError('the tool saved no report')
    causes = json.loads((root / saved[1]).read_text(encoding='utf-8'))['answer']['root_causes']
    if [(c['fault_type'], c['location'], c['topic']) for c in causes] != [
            ('wrong_remap', '/object_detector', '/camera/image')]:
        raise ShotError('the report does not name the injected root cause alone; record again')


def check_private(line, private):
    for name in private:
        if re.search(rf'(?<!\w){re.escape(name)}(?!\w)', line):
            raise ShotError('a shot printed your user name, host name or home folder')


def cut():
    """Return the clips as one GIF, with their captions."""
    inputs, filters = [], []
    for number, clip in enumerate(CLIPS):
        inputs += ['-i', path(clip)]
        filters.append(f'[{number}]{edit(clip, number)}[clip{number}]')
    joined = ''.join(f'[clip{number}]' for number in range(len(CLIPS)))
    filters.append(f'{joined}concat=n={len(CLIPS)}')
    # In three passes, as one would hold every frame in memory.
    video, palette = '/tmp/video.mkv', '/tmp/palette.png'
    ffmpeg = 'ffmpeg', '-v', 'error', '-y'
    in_screen(*ffmpeg, *inputs, '-filter_complex', ';'.join(filters), *LOSSLESS, video)
    # 64 colors look the same as 256, and make the file a third smaller.
    in_screen(*ffmpeg, '-i', video, '-vf', 'palettegen=max_colors=64', palette)
    return in_screen(*ffmpeg, '-i', video, '-i', palette,
                     '-lavfi', 'paletteuse=dither=none:diff_mode=rectangle',
                     '-f', 'gif', '-loop', '0', '-')


def edit(clip, number):
    if clip.beside_rviz:
        shown = f'split[l{number}][r{number}];[l{number}]{ARM}[arm{number}];' \
                f'[r{number}]{SIDE}[side{number}];[arm{number}][side{number}]hstack'
    else:
        shown = WIDE
    steps = [shown, f'pad={WIDTH}:{HEIGHT}:0:0:black',
             write_on(clip.name, clip.caption, 36, '(w-text_w)/2',
                      f'{SHOWN_HEIGHT}+({CAPTION_HEIGHT}-text_h)/2')]
    speed = 1
    if clip.sped_up:
        speed = math.ceil(length(clip) / WAIT_S)
        steps.append(write_on(f'{clip.name}-speed', f'{speed}× speed', 40, 'w-text_w-40',
                              f'{SHOWN_HEIGHT}-text_h-40',
                              'fontcolor=black:box=1:boxcolor=#ffd23f:boxborderw=16'))
    return ','.join([*steps, f'setpts=(PTS-STARTPTS)/{speed}', f'fps={FPS}', 'setsar=1'])


def write_on(name, text, size, x, y, style='fontcolor=white'):
    # From a file, as quotes and commas would need escaping.
    file = f'/tmp/{name}.txt'
    in_screen('sh', '-c', 'printf %s "$1" > "$2"', 'sh', text, file)
    return f'drawtext=fontfile={FONT}:textfile={file}:fontsize={size}:x={x}:y={y}:{style}'


def length(clip):
    return float(in_screen('ffprobe', '-v', 'error', '-show_entries', 'format=duration',
                           '-of', 'csv=p=0', path(clip)))


def in_screen(*command):
    result = subprocess.run(
        ['docker', 'exec', '-e', f'DISPLAY={screen.DISPLAY}', screen.CONTAINER, *command],
        capture_output=True)
    if result.returncode:
        raise ShotError(result.stderr.decode().strip())
    return result.stdout


def say(text):
    print(text, flush=True)


if __name__ == '__main__':
    sys.exit(main())
