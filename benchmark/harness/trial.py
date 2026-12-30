"""One trial: launch, inject, record, check and save."""
import hashlib
import sys
import uuid

from harness.checks import check_trial
from harness.injection import Injection
from harness.lab import NODES, TrialFailure

ATTEMPTS = 3


def record_trial(scenario, out, log, lab):
    """
    Save a scenario's next valid recording under a random ID, and return its entry in the log.

    Return None if the scenario is broken: every attempt was discarded.
    """
    for attempt in range(1, ATTEMPTS + 1):
        say(f'{scenario["id"]}, attempt {attempt} of {ATTEMPTS}')
        try:
            return _save(_record_once(scenario, lab), scenario['id'], out, log)
        except TrialFailure as failure:
            log.add_discarded(scenario['id'], str(failure))
            say(f'Discarded: {failure}')
    say(f'{scenario["id"]} is broken: {ATTEMPTS} trials in a row were discarded.')
    return None


def _record_once(scenario, lab):
    """Return a valid recording, or raise TrialFailure."""
    say('Checking a healthy pipeline...')
    try:
        lab.check_healthy_pipeline()
    except TrialFailure as failure:
        raise TrialFailure(f'healthy launch: {failure}') from failure
    say('Launching the scenario and recording it...')
    injection = Injection(**scenario['injection'])
    observed = lab.observe(injection)
    check_trial(observed, injection.processes(NODES), scenario['recording_check'])
    return observed.recording


def _save(recording, scenario_id, out, log):
    recording_id = uuid.uuid4().hex
    path = recording_path(out, recording_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(recording)
    return log.add_recording(recording_id, hashlib.sha256(recording).hexdigest(), scenario_id)


def recording_path(out, recording_id):
    return out / 'recordings' / f'{recording_id}.json'


def say(text):
    print(text, file=sys.stderr, flush=True)
