"""Record the whole video. Needs the same images as the shots, and replaces the same containers."""
import struct
import subprocess
import sys
from pathlib import Path

FILM = Path(__file__).parents[1]


def seconds(gif):
    """Return how long the frames of a GIF are shown, from their graphic control extensions.

    It goes from block to block, as the bytes that start an extension can also be in an image.
    """
    def colors(flags):
        return 3 * 2 ** ((flags & 7) + 1) if flags & 0x80 else 0

    total, at = 0, 13 + colors(gif[10])
    while gif[at] != 0x3b:  # the end of the file
        if gif[at] == 0x21:  # an extension
            if gif[at + 1] == 0xf9:
                total += struct.unpack('<H', gif[at + 4:at + 6])[0]
            at += 2
        else:
            assert gif[at] == 0x2c, f'not a GIF block at byte {at}'
            at += 11 + colors(gif[at + 9])  # an image, and its code size
        while gif[at]:  # its data, in parts that start with their length
            at += 1 + gif[at]
        at += 1
    return total / 100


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
