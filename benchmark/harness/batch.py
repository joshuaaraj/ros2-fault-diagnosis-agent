"""Carries out a plan. Whatever is finished stays, so it can be stopped at any time."""
import hashlib
import json
import shutil
import time

from harness.lab import Diagnoser, LabError
from harness.plan import RULES_ONLY, check_same
from harness.spending import cost
from harness.trial import record_trial, recording_path, say
from scorer.inputs import InputError

LOCAL_MODEL = 'qwen3.5:9b'
# Before each rerun of a diagnosis that the model's server failed. It may be restarting.
RERUN_WAITS_S = (10, 60)
# An outage would otherwise turn all the diagnoses that are left into failures.
MOST_SERVER_FAILURES = 3


class Batch:
    """
    Its folders, in the run's own:

    - `<run>/<recording>/<variant>/`: the finished diagnoses, which are the ones to score
    - `unscored/<run>/<recording>/<variant>/`: those that a server failed or the budget stopped
    - `unfinished/`: the diagnosis that is being made
    """

    def __init__(self, out, plan, scenarios, log, lab, spending):
        self._out, self._plan, self._scenarios = out, plan, scenarios
        self._log, self._lab, self._spending = log, lab, spending
        self._broken = set()
        self._server_failures = 0  # in a row, each after its reruns

    def carry_out(self):
        for number, job in enumerate(self._plan.jobs, 1):
            if self._log.excludes(job.scenario) or self.report(job):
                continue
            if job.run == 'reference' and self._spending.cap() is None:
                continue
            entry = self._log.recording(job.scenario, job.trial) or self._record(job.scenario)
            if entry:
                say(f'[{number}/{len(self._plan.jobs)}] {job}')
                self._diagnose(job, entry)

    def missing(self):
        """Return the jobs without a diagnosis to score, apart from excluded scenarios."""
        return [job for job in self._plan.jobs if not self._log.excludes(job.scenario)
                and not self._has(job, self._scored)]

    def report(self, job):
        """Return the final report of a job, or None. One that hit the spending cap is final too."""
        for place in (self._scored, self._capped):
            if self._has(job, place):
                return _read_report(place(job, self._log.recording(job.scenario, job.trial)))
        return None

    def _has(self, job, place):
        entry = self._log.recording(job.scenario, job.trial)
        return entry is not None and place(job, entry).exists()

    def _scored(self, job, entry):
        return self._out / job.run / entry['id'] / job.variant

    def _unscored(self, job, entry, name):
        return self._out / 'unscored' / job.run / entry['id'] / job.variant / name

    def _capped(self, job, entry):
        return self._unscored(job, entry, 'spending-cap')

    def _record(self, scenario):
        if scenario in self._broken:
            return None
        self._check_code()
        entry = record_trial(self._scenarios[scenario], self._out, self._log, self._lab)
        if entry is None:
            self._broken.add(scenario)
        return entry

    def _check_code(self):
        """The images and files are used until the end, so they must not change on the way."""
        check_same(self._out / 'plan.json', 'versions', self._plan.versions,
                   {**self._plan.versions, **self._lab.code_versions()})

    def _diagnose(self, job, entry):
        content = recording_path(self._out, entry['id']).read_bytes()
        if hashlib.sha256(content).hexdigest() != entry['sha256']:
            raise InputError(f'recording {entry["id"]} is not the one that was logged')
        while True:
            self._check_code()
            report, folder = self._attempt(job, content)
            self._check_report(job, entry, report)
            llm = report['llm'] or {'failed_by': None}
            if llm['failed_by'] == 'cap':
                # Our budget stopped it, so it says nothing about the model.
                say(f'Not scored: {llm["error"]}')
                return _move(folder, self._capped(job, entry))
            reruns = self._log.reruns(job.run, job.variant, entry['id'])
            if llm['failed_by'] != 'server' or reruns >= len(RERUN_WAITS_S):
                _move(folder, self._scored(job, entry))
                return self._watch_server(report['llm'])
            say(f'To be rerun: {llm["error"]}')
            self._log.add_rerun(job.run, job.variant, entry['id'], llm['error'])
            _move(folder, self._unscored(job, entry, f'server-error-{reruns + 1}'))
            time.sleep(RERUN_WAITS_S[reruns])
            if job.run == 'reference' and self._spending.cap() is None:
                return None

    def _watch_server(self, llm):
        """Stop the run if the model's server failed several diagnoses in a row."""
        if llm:
            failed = llm['failed_by'] == 'server'
            self._server_failures = self._server_failures + 1 if failed else 0
        if self._server_failures >= MOST_SERVER_FAILURES:
            raise LabError(f'the model\'s server failed {MOST_SERVER_FAILURES} diagnoses in a row, '
                           f'and each counts as a failure: {llm["error"]}. Repair it, then give '
                           'the same command again')

    def _attempt(self, job, content):
        """Return a new report, and the folder that it is in."""
        folder = self._out / 'unfinished'
        if folder.exists():
            shutil.rmtree(folder)
        diagnoser = Diagnoser(job.variant, manifest=job.run != 'no-manifest')
        if job.run == 'reference':
            model, cap = self._plan.settings['reference_model'], self._spending.cap()
            diagnoser = diagnoser._replace(
                model=model, effort=self._plan.settings['effort'], max_dollars=cap)
            self._spending.reserve(cap, model, job.variant)
        elif job.variant != RULES_ONLY:
            diagnoser = diagnoser._replace(model=LOCAL_MODEL, seed=job.seed)
        self._lab.diagnose(content, folder, diagnoser)
        report = _read_report(folder)
        if job.run == 'reference':
            self._spending.settle(cost(report))
        return report, folder

    def _check_report(self, job, entry, report):
        if (report['variant'], report['recording']['sha256']) != (job.variant, entry['sha256']):
            raise LabError(f'the report of {job} is about another variant or recording')
        build = (report['llm'] or {}).get('build')  # null if the server was never reached
        if job.run != 'reference' and build:
            check_same(self._out / 'plan.json', 'versions', self._plan.versions,
                       {**self._plan.versions, 'local_model_build': build})


def _read_report(folder):
    found = list(folder.rglob('report.json'))
    if len(found) != 1:
        raise InputError(f'{folder} has {len(found)} reports instead of 1')
    return json.loads(found[0].read_text(encoding='utf-8'))


def _move(folder, to):
    to.parent.mkdir(parents=True, exist_ok=True)
    folder.rename(to)
