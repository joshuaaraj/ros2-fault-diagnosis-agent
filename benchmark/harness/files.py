"""Saves the files that a resumed run depends on."""
import fcntl
import json
from contextlib import contextmanager

from scorer.inputs import InputError


def save_json(path, value):
    """Write or replace a file in one step, so that a crash can't leave half of it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + '.new')
    new.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    new.replace(path)


@contextmanager
def locked(path):
    """Keep other commands away from what a lock file stands for. A crash frees it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as file:
        try:
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise InputError(f'another command is using {path.parent}') from error
        yield
