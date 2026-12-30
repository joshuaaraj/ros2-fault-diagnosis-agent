"""Projects what the reference model will cost from a few diagnoses."""
from harness.plan import LLM_VARIANTS, reference_diagnoses
from harness.spending import BUDGET, DIAGNOSIS_CAP, cost
from scorer.inputs import InputError

# One fault that the rules read off the graph, one of rates and one of frames.
SCENARIOS = ('B1', 'B7', 'B9')


def project(reports, settings, scenarios, spent):
    """
    Return the projection for a full run with these settings, as text.

    `spent` is the total so far, with the pilot.
    """
    lines, projected, mean = [], 0, DIAGNOSIS_CAP
    planned = reference_diagnoses(settings, scenarios)
    for variant in LLM_VARIANTS:
        # What a server failed was cheap, but won't be in the full run.
        costs = [cost(r) for r in reports if r['variant'] == variant
                 and r['llm'] and r['llm']['failed_by'] != 'server']
        # The hybrid doesn't ask the LLM about a healthy system, unless a check fails.
        count = sum(v == variant and not (v == 'hybrid' and scenarios[s]['group'] == 'healthy')
                    for s, v in planned)
        if not count:
            continue
        if not costs:
            raise InputError(f'no {variant} diagnosis of the pilot worked, so there is nothing to '
                             'project from; see `unscored` in its folder')
        mean = sum(costs) / len(costs)
        projected += mean * count
        lines.append(f'{variant}: {count} paid diagnoses at ${mean:.3f} = ${mean * count:.2f} '
                     f'(the pilot had {len(costs)}, up to ${max(costs):.3f})')
    total = spent + projected
    # The last diagnosis starts only if its whole cap is left.
    fits = total - mean + DIAGNOSIS_CAP <= BUDGET
    return '\n'.join([
        *lines,
        f'Projected: ${projected:.2f}, and ${total:.2f} with the ${spent:.2f} spent so far.',
        f'This {"fits" if fits else "is over"} the budget of ${BUDGET}, with ${DIAGNOSIS_CAP} '
        'left to start the last diagnosis. The hard scenarios are not in the pilot, and may cost '
        'more.'])
