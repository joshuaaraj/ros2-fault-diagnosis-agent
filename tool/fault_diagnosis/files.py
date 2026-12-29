"""Input files and output folders."""
import hashlib
import json
import os
import secrets
import time
from pathlib import Path
from typing import NamedTuple


class InputError(Exception):
    """An input the tool can't use. The message is shown to the user as it is."""


class InputFile(NamedTuple):
    path: Path
    content: bytes

    @property
    def identity(self):
        return {'path': str(self.path), 'sha256': hashlib.sha256(self.content).hexdigest()}


def read_input(path):
    try:
        return InputFile(Path(path), Path(path).read_bytes())
    except OSError as error:
        raise InputError(f'cannot read {path}: {error.strerror}') from error


def new_id():
    """Return an ID that starts with the time and is unique even within one second."""
    return time.strftime('%Y%m%dT%H%M%SZ', time.gmtime()) + '-' + secrets.token_hex(2)


def make_folder(path):
    """Create a folder, with its parents, owned like the folder it is created in."""
    path = Path(path)
    if path.is_dir():
        return
    make_folder(path.parent)
    path.mkdir(exist_ok=True)
    _match_owner(path)


def write_json(path, value, indent=2):
    """Write a new file. An existing one is never overwritten."""
    make_folder(path.parent)
    with open(path, 'x', encoding='utf-8') as file:
        json.dump(value, file, indent=indent)
        file.write('\n')
    _match_owner(path)


def write_json_lines(path, values):
    """Write a new file with one value on each line."""
    make_folder(path.parent)
    with open(path, 'x', encoding='utf-8') as file:
        file.writelines(json.dumps(value) + '\n' for value in values)
    _match_owner(path)


def _match_owner(path):
    # The recorder's container runs as root, but its output belongs to whoever owns the
    # mounted folder.
    if os.geteuid() == 0:
        parent = path.parent.stat()
        os.chown(path, parent.st_uid, parent.st_gid)
