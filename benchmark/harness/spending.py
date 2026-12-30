"""What the reference model has cost so far, over all pilots and runs."""
import json

from harness.files import save_json
from scorer.inputs import InputError

BUDGET = 20
# The most that one diagnosis may cost. It counts in full until the real cost is known.
DIAGNOSIS_CAP = 2
# With less left, the tool would refuse even a first request.
LEAST_CAP = 0.5


class Spending:
    def __init__(self, path):
        self._path = path
        self._entries = []
        if path.exists():
            try:
                self._entries = json.loads(path.read_text(encoding='utf-8'))
                self.total
            except (ValueError, KeyError, TypeError) as error:
                raise InputError(f'{path} is damaged, so nobody knows what is left of the '
                                 f'budget: {error!r}') from error

    @property
    def total(self):
        return sum(entry['dollars'] for entry in self._entries)

    def cap(self):
        """Return what the next diagnosis may cost, or None if the budget is used up."""
        cap = round(min(DIAGNOSIS_CAP, BUDGET - self.total), 6)
        return cap if cap >= LEAST_CAP else None

    def reserve(self, cap, model, variant):
        """Count a diagnosis with its cap, before it starts, so a crash can't hide its cost."""
        self._entries.append(
            {'model': model, 'variant': variant, 'dollars': cap, 'known': False})
        save_json(self._path, self._entries)

    def settle(self, dollars):
        """Replace the last reservation by what the diagnosis cost."""
        self._entries[-1].update(dollars=dollars, known=True)
        save_json(self._path, self._entries)


def cost(report):
    """Return the most that a diagnosis cost, with requests that may have been billed."""
    llm = report['llm']
    return llm['dollars'] + llm['dollars_at_risk'] if llm else 0
