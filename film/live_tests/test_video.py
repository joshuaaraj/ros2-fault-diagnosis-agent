"""Record the whole video. Needs the same images as the shots, and replaces the same containers."""
import struct
import subprocess
import sys
from pathlib import Path

FILM = Path(__file__).parents[1]


def seconds(gif):
    """Return how long the frames of a GIF are shown, from their graphic control extensions."""
    parts = gif.split(b'\x21\xf9\x04')[1:]
    return sum(struct.unpack('<H', part[1:3])[0] for part in parts) / 100


def test_one_command_records_a_video_of_60_seconds(tmp_path):
    video = tmp_path / 'video.gif'
    result = subprocess.run([sys.executable, FILM / 'video.py', '--output', video],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr

    gif = video.read_bytes()
    assert gif.startswith(b'GIF89a')
    assert struct.unpack('<HH', gif[6:10]) == (1680, 1000)
    assert 55 <= seconds(gif) <= 65
    assert b'NETSCAPE2.0' in gif  # it repeats
    assert len(gif) < 5_000_000
