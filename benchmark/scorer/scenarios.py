"""Scenario files: each one's group, true root causes and committed predictions."""
import yaml

GROUPS = ('base', 'hard', 'healthy')


def load_scenarios(folder):
    """Return every scenario by ID, in the order B1..B10, H1..H8, N1..N4.

    A file may hold more than the scorer reads, such as its launch change.
    """
    scenarios = [yaml.safe_load(path.read_text(encoding='utf-8'))
                 for path in folder.glob('*.yaml')]
    scenarios.sort(key=lambda s: (GROUPS.index(s['group']), int(s['id'][1:])))
    return {s['id']: s for s in scenarios}
