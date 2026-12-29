"""The trial log: the only file that links a recording to its scenario. The scorer reads it."""
import json

TRIALS_PER_SCENARIO = 5


class TrialLog:
    """Saved after every change, so that an interrupted run keeps what it has."""

    def __init__(self, path):
        self.path = path
        if path.exists():
            self.content = json.loads(path.read_text(encoding='utf-8'))
        else:
            self.content = {
                'trials_per_scenario': TRIALS_PER_SCENARIO, 'recordings': [],
                'excluded_scenarios': [], 'discarded_trials': [], 'setup_reruns': []}

    def next_trial(self, scenario):
        """Return the number of the scenario's next trial, or None if it has them all."""
        done = sum(r['scenario'] == scenario for r in self.content['recordings'])
        return done + 1 if done < self.content['trials_per_scenario'] else None

    def add_recording(self, recording_id, sha256, scenario, trial):
        self._add('recordings', {
            'id': recording_id, 'sha256': sha256, 'scenario': scenario, 'trial': trial})

    def add_discarded(self, scenario, reason):
        self._add('discarded_trials', {'scenario': scenario, 'reason': reason})

    def _add(self, section, entry):
        self.content[section].append(entry)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # Replaced in one step, so a crash can't leave half a log.
        new = self.path.with_suffix('.new')
        new.write_text(json.dumps(self.content, indent=2) + '\n', encoding='utf-8')
        new.replace(self.path)
