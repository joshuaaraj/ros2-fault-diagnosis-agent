"""The trial log: the only file that links a recording to its scenario. The scorer reads it."""
import json

from harness.files import save_json

TRIALS_PER_SCENARIO = 5


class TrialLog:
    """Saved after every change, so that an interrupted command keeps what it has."""

    def __init__(self, path):
        self.path = path
        if path.exists():
            self.content = json.loads(path.read_text(encoding='utf-8'))
        else:
            self.content = {
                'trials_per_scenario': TRIALS_PER_SCENARIO, 'recordings': [],
                'excluded_scenarios': [], 'discarded_trials': [], 'setup_reruns': []}

    @property
    def planned(self):
        return self.content['trials_per_scenario']

    def set_up(self, planned, excluded):
        """Start the log of a whole run. `excluded` is {scenario: reason}."""
        self.content['trials_per_scenario'] = planned
        self.content['excluded_scenarios'] = [
            {'scenario': scenario, 'reason': reason} for scenario, reason in excluded.items()]
        save_json(self.path, self.content)

    def recordings(self, scenario):
        return [r for r in self.content['recordings'] if r['scenario'] == scenario]

    def recording(self, scenario, trial):
        return next((r for r in self.recordings(scenario) if r['trial'] == trial), None)

    def excludes(self, scenario):
        return any(e['scenario'] == scenario for e in self.content['excluded_scenarios'])

    def add_recording(self, recording_id, sha256, scenario):
        """Log a scenario's next trial, and return its entry."""
        entry = {'id': recording_id, 'sha256': sha256, 'scenario': scenario,
                 'trial': len(self.recordings(scenario)) + 1}
        self._add('recordings', entry)
        return entry

    def add_discarded(self, scenario, reason):
        self._add('discarded_trials', {'scenario': scenario, 'reason': reason})

    def reruns(self, run, variant, recording_id):
        """Return how often this diagnosis was started again."""
        wanted = {'run': run, 'variant': variant, 'recording': recording_id}
        return sum(wanted.items() <= r.items() for r in self.content['setup_reruns'])

    def add_rerun(self, run, variant, recording_id, reason):
        self._add('setup_reruns', {
            'run': run, 'variant': variant, 'recording': recording_id, 'reason': reason})

    def _add(self, section, entry):
        self.content[section].append(entry)
        save_json(self.path, self.content)
