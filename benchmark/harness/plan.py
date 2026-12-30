"""Everything that a whole run will do, decided and saved before it starts."""
import json
import random
import secrets
import uuid
from collections import Counter
from typing import NamedTuple, Optional

from harness.files import save_json
from scorer.inputs import VARIANTS, InputError

RULES_ONLY, *LLM_VARIANTS = VARIANTS


class Job(NamedTuple):
    """One diagnosis."""
    run: str  # local, reference or no-manifest
    scenario: str
    trial: int
    variant: str
    seed: Optional[int] = None  # only for the local model

    def __str__(self):
        return f'{self.scenario} trial {self.trial}, {self.variant} ({self.run})'


def make_jobs(settings, scenarios, seed):
    """
    Return every diagnosis, in the order in which to make them.

    The trials of the local run are shuffled, and the variants within each. The other two runs
    follow, each shuffled too. They need only recordings that are there by then. The reference
    model starts with what scoring.md would cut last, in case the budget runs out.
    """
    rng = random.Random(seed)
    kept = [s for s in settings['scenarios'] if s not in settings['excluded']]
    jobs = []
    if 'local' in settings['runs']:
        launches = [s for s in kept for _ in range(settings['trials'])]
        rng.shuffle(launches)
        trials = Counter()
        for scenario in launches:
            trials[scenario] += 1
            jobs += [Job('local', scenario, trials[scenario], variant)
                     for variant in rng.sample(VARIANTS, len(VARIANTS))]
    for run in ('reference', 'no-manifest'):
        if run in settings['runs']:
            covered = (reference_diagnoses(settings, scenarios) if run == 'reference' else
                       [(s, v) for s in kept for v in VARIANTS
                        if scenarios[s]['group'] != 'hard'])
            rng.shuffle(covered)
            if run == 'reference':
                covered.sort(key=lambda c: (c[1] == 'LLM-only', scenarios[c[0]]['group'] == 'base'))
            jobs += [Job(run, scenario, 1, variant) for scenario, variant in covered]
    seeds = rng.sample(range(2**31), len(jobs))
    return [job._replace(seed=seed) if job.run != 'reference' and job.variant != RULES_ONLY
            else job for job, seed in zip(jobs, seeds)]


def reference_diagnoses(settings, scenarios):
    """Return the scenario and variant of every diagnosis by the reference model."""
    return [(s, v) for s in settings['scenarios'] if s not in settings['excluded']
            for v in LLM_VARIANTS
            if v != 'LLM-only' or scenarios[s]['group'] not in settings['cut_llm_only']]


class Plan(NamedTuple):
    run_id: str
    settings: dict
    versions: dict
    jobs: list


def open_plan(path, settings, versions, scenarios, commit):
    """Return the saved plan of a run that goes on, or save a new one."""
    if not path.exists():
        seed = secrets.randbelow(2**31)
        plan = Plan(uuid.uuid4().hex, settings, versions, make_jobs(settings, scenarios, seed))
        save_json(path, {**plan._asdict(), 'order_seed': seed, 'commit': commit,
                         'jobs': [job._asdict() for job in plan.jobs]})
        return plan
    try:
        saved = json.loads(path.read_text(encoding='utf-8'))
        plan = Plan(saved['run_id'], saved['settings'], saved['versions'],
                    [Job(**job) for job in saved['jobs']])
    except (ValueError, KeyError, TypeError) as error:
        raise InputError(f'{path} is damaged: {error!r}') from error
    for what, old, new in (('settings', plan.settings, settings),
                           ('versions', plan.versions, versions)):
        check_same(path, what, old, new)
    return plan


def check_same(path, what, old, new):
    changed = [f'{key} was {old.get(key)}, and is now {new.get(key)}'
               for key in {**old, **new} if old.get(key) != new.get(key)]
    if changed:
        raise InputError(f'{path} was started with other {what}, so it cannot go on: '
                         f'{"; ".join(changed)}. Restore them, or start again with another --out')
