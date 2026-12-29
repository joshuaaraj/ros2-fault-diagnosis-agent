"""Turns marked diagnoses into the result sentence and tables, as Markdown."""
from collections import Counter
from statistics import median

from scorer.inputs import MAJORITY, VARIANTS
from scorer.marking import INCOMPLETE
from scorer.scenarios import GROUPS
from scorer.significance import show_p, sign_test, significant, wilson

LLM_VARIANTS = ('hybrid', 'LLM-only')
RUN_TITLES = {'local': 'local model', 'reference': 'reference model',
              'no-manifest': 'without a manifest'}
REFERENCE_MARGIN = 3
REFERENCE_RUNS = 18


def render(scenarios, trials, runs):
    """Return the whole result. `runs` maps each run's name to its diagnoses."""
    every_scenario = scenarios
    scenarios = {s: v for s, v in scenarios.items() if s not in trials.excluded}
    local = runs['local']
    verdicts = _verdicts(scenarios, trials, local)
    predictions = {(s, v): p == 'right'
                   for s, scenario in every_scenario.items()
                   for v, p in scenario['predicted'].items()}
    missing = _missing(scenarios, trials, local)

    sections = [['# Benchmark results'],
                _result(every_scenario, trials, verdicts, predictions, missing),
                _groups(every_scenario, verdicts, predictions),
                _grid(every_scenario, trials, local, verdicts, predictions)]
    if missing:
        sections.insert(2, ['## Missing', '', *(f'- {line}' for line in missing)])
    if 'reference' in runs:
        sections.append(_reference(scenarios, local, runs['reference'], bool(missing)))
    if 'no-manifest' in runs:
        sections.append(_no_manifest(scenarios, runs['no-manifest']))
    sections += [_secondary(name, run, trials) for name, run in runs.items()]
    sections.append(_discarded(trials))
    return '\n\n'.join('\n'.join(section) for section in sections) + '\n'


def _verdicts(scenarios, trials, local):
    """Return {(scenario, variant): right or not}, leaving out any with a missing trial."""
    verdicts = {}
    for scenario in scenarios:
        for variant in VARIANTS:
            correct = _correct(local, scenario, variant)
            if len(correct) == trials.planned:
                verdicts[scenario, variant] = sum(correct) >= MAJORITY[trials.planned]
    return verdicts


def _correct(run, scenario, variant):
    return [d.mark.kind == 'correct' for (s, _, v), d in run.items()
            if (s, v) == (scenario, variant)]


def _missing(scenarios, trials, local):
    recorded = set(trials.recordings.values())
    lines = []
    for scenario in scenarios:
        numbers = range(1, trials.planned + 1)
        if not any((scenario, t) in recorded for t in numbers):
            lines.append(f'{scenario}: no recordings')
            continue
        for t in numbers:
            if (scenario, t) not in recorded:
                lines.append(f'{scenario} trial {t}: no recording')
                continue
            absent = [v for v in VARIANTS if (scenario, t, v) not in local]
            if absent:
                lines.append(f'{scenario} trial {t}: no {" or ".join(absent)} report')
    return lines


def _members(scenarios, group):
    return [s for s, scenario in scenarios.items() if scenario['group'] == group]


def _faulty(scenarios):
    return [s for s, scenario in scenarios.items() if scenario['group'] != 'healthy']


def _compare(verdicts, variant, other, scenarios):
    """Return the scenarios that a variant wins and loses against another."""
    both = [s for s in scenarios if (s, variant) in verdicts and (s, other) in verdicts]
    return ([s for s in both if verdicts[s, variant] and not verdicts[s, other]],
            [s for s in both if verdicts[s, other] and not verdicts[s, variant]])


def _count(n, singular, plural):
    return f'{n} {singular if n == 1 else plural}'


def _sentence(wins, losses):
    if significant(wins, losses):
        return ('The LLM helped on this benchmark.' if wins > losses
                else 'The LLM made diagnosis worse on this benchmark.')
    if wins:
        return (f'No detectable difference: {_count(wins, "win", "wins")} and '
                f'{_count(losses, "loss", "losses")} for the LLM.')
    return 'No detectable difference: the LLM fixed none of the scenarios the rules got wrong.'


def _result(scenarios, trials, verdicts, predictions, missing):
    faulty = _faulty(scenarios)
    scored = [s for s in faulty if s not in trials.excluded]
    of_all = f'{len(scored)} of the ' if len(scored) < len(faulty) else 'the '
    lines = ['## Result', '']
    if missing:
        lines.append('No result sentence: reports are missing, as listed below. '
                     'Tables cover only what is there.')
    else:
        wins, losses = _compare(verdicts, 'hybrid', 'rules-only', faulty)
        p = show_p(sign_test(len(wins), len(losses)))
        lines += [f'> {_sentence(len(wins), len(losses))}', '',
                  f'Hybrid against rules-only on {of_all}{len(faulty)} base and hard scenarios: '
                  f'{_tally(wins, losses)} An exact two-sided sign test gives p = {p}.']
        if significant(len(wins), len(losses)) and len(wins) > len(losses):
            groups = Counter(scenarios[s]['group'] for s in wins)
            lines.append(
                f'The wins came from {groups["base"]} base and {groups["hard"]} hard scenarios. '
                "The hard ones were chosen to defeat the rules, so wins there don't show that "
                'the LLM helps in general.')
    if trials.excluded:
        lines += ['', 'Excluded for every variant, and not counted in any result:', '',
                  *(f'- {s}: {reason}' for s, reason in trials.excluded.items())]
    wins, losses = map(len, _compare(predictions, 'hybrid', 'rules-only', faulty))
    return lines + ['', f'Predicted: {_sentence(wins, losses)} '
                        f'(p = {show_p(sign_test(wins, losses))})']


def _tally(wins, losses):
    def part(scenarios, singular, plural):
        names = f' ({", ".join(scenarios)})' if scenarios else ''
        return _count(len(scenarios), singular, plural) + names
    return f'{part(wins, "win", "wins")}, {part(losses, "loss", "losses")}.'


def _groups(scenarios, verdicts, predictions):
    rows = []
    for group in GROUPS:
        members = _members(scenarios, group)
        row = [group]
        for variant in VARIANTS:
            row.append(_share(verdicts, members, variant, interval=True))
            if variant != 'LLM-only':
                row.append(_share(predictions, members, variant))
        rows.append(row)
    faulty = _faulty(scenarios)
    lines = ['## Scenarios right per group', '', *_table(['Group', *_with_predictions()], rows),
             '', 'On the base and hard scenarios together:', '']
    for variant, other in (('hybrid', 'rules-only'), ('LLM-only', 'rules-only'),
                           ('LLM-only', 'hybrid')):
        wins, losses = map(len, _compare(verdicts, variant, other, faulty))
        lines.append(f'- {variant} against {other}: {_count(wins, "win", "wins")}, '
                     f'{_count(losses, "loss", "losses")}.')
    return lines + [
        '', 'Intervals are 95% Wilson intervals. They are a rough guide to small numbers, because '
        'the scenarios were chosen, not sampled. The hybrid and the rules always tie on healthy '
        "scenarios, so matching scores there don't show that the LLM is safe."]


def _with_predictions():
    return ['rules-only', 'rules-only predicted', 'hybrid', 'hybrid predicted', 'LLM-only']


def _share(verdicts, members, variant, interval=False):
    known = [verdicts[s, variant] for s in members if (s, variant) in verdicts]
    text = f'{sum(known)} of {len(known)}'
    if interval and known:
        low, high = wilson(sum(known), len(known))
        text += f' ({100 * low:.0f}-{100 * high:.0f}%)'
    return text


def _grid(scenarios, trials, local, verdicts, predictions):
    rows = []
    for scenario in scenarios:
        row = [scenario]
        for variant in VARIANTS:
            correct = _correct(local, scenario, variant)
            verdict = verdicts.get((scenario, variant))
            row.append('excluded' if scenario in trials.excluded else
                       f'{sum(correct)}/{len(correct)} '
                       + ('incomplete' if verdict is None else _word(verdict))
                       + _unchecked(local, scenario, variant))
            if variant != 'LLM-only':
                predicted = predictions[scenario, variant]
                row.append(_word(predicted) if verdict in (None, predicted)
                           else f'**{_word(predicted)} (prediction wrong)**')
        rows.append(row)
    return ['## Every scenario', '', *_table(['Scenario', *_with_predictions()], rows), '',
            f'Correct trials, out of {trials.planned}. A scenario is right with at least '
            f'{MAJORITY[trials.planned]}. No prediction was made for LLM-only.']


def _unchecked(local, scenario, variant):
    n = sum(d.outcome == INCOMPLETE for (s, _, v), d in local.items()
            if (s, v) == (scenario, variant))
    return f' (checks incomplete in {n})' if n else ''


def _word(verdict):
    return 'right' if verdict else 'wrong'


def _reference(scenarios, local, reference, incomplete):
    # Everything here is about one recording per scenario, so there is no vote.
    marks = {}
    for prefix, run in (('local ', local), ('reference ', reference)):
        for (scenario, trial, variant), diagnosis in run.items():
            if trial == 1:
                column = variant if variant == 'rules-only' else prefix + variant
                marks[scenario, column] = diagnosis.mark.kind == 'correct'
    columns = ['rules-only', 'local hybrid', 'reference hybrid', 'local LLM-only',
               'reference LLM-only']
    rows = [[group, *(_share(marks, _members(scenarios, group), c) for c in columns)]
            for group in GROUPS]
    lines = ['## Reference model', '', *_table(['Group', *columns], rows), '',
             "Diagnoses right on each scenario's first valid recording."]

    faulty = _faulty(scenarios)
    ran = [s for s in faulty if (s, 'reference hybrid') in marks]
    net, sums = {}, []
    for name in ('local', 'reference'):
        wins, losses = map(len, _compare(marks, f'{name} hybrid', 'rules-only', ran))
        net[name] = wins - losses
        sums.append(f'{name} {wins} - {losses} = {net[name]}')
    lines += ['', f'Net wins over the rules: {", ".join(sums)}.', '']
    if len(ran) < REFERENCE_RUNS:
        lines.append(f'No sentence, counts only: {len(ran)} of {REFERENCE_RUNS} hybrid runs.')
    elif incomplete:
        lines.append('No sentence: reports are missing from the local run.')
    else:
        ahead = net['reference'] - net['local'] >= REFERENCE_MARGIN
        lines += ['> ' + ('A stronger model appears to do better here.' if ahead
                          else 'We saw no sign that model strength was the limit.'), '',
                  'Suggestive only: this rests on one trial per scenario, and the two models also '
                  'differ in thinking and output limits.']
    return lines + _no_report(reference, scenarios, LLM_VARIANTS)


def _no_manifest(scenarios, run):
    marks = {(s, v): d.mark.kind == 'correct' for (s, _, v), d in run.items()}
    groups = {g: _members(scenarios, g) for g in ('base', 'healthy')}
    rows = [[s, *(_word(marks[s, v]) if (s, v) in marks else 'no report' for v in VARIANTS)]
            for members in groups.values() for s in members]
    rows += [[g, *(_share(marks, members, v) for v in VARIANTS)] for g, members in groups.items()]
    return ['## Without a manifest', '', *_table(['Scenario', *VARIANTS], rows), '',
            "Exploratory: one diagnosis of each scenario's first valid recording. For a QoS "
            "mismatch, either endpoint's node is accepted.",
            *_no_report(run, [s for members in groups.values() for s in members], VARIANTS)]


def _no_report(run, scenarios, variants):
    absent = [f'{s} {v}' for s in scenarios for v in variants if (s, 1, v) not in run]
    return ['', f'No report: {", ".join(absent)}.'] if absent else []


def _secondary(name, run, trials):
    variants = LLM_VARIANTS if name == 'reference' else VARIANTS
    columns = []
    for variant in variants:
        diagnoses = [d for (_, _, v), d in run.items() if v == variant]
        kinds = Counter(d.mark.kind for d in diagnoses)
        used = [d.llm for d in diagnoses if d.llm is not None]
        column = {
            'Diagnoses': len(diagnoses),
            'Correct': kinds['correct'],
            'Wrong diagnoses': kinds['wrong diagnosis'],
            'Missed faults': kinds['missed fault'],
            'False alarms': kinds['false alarm'],
            '"I don\'t know"': kinds["I don't know"],
            '"No answer"': kinds['no answer'],
            '"No fault found, but checks incomplete"':
                sum(d.outcome == INCOMPLETE for d in diagnoses),
            'Root causes missed': sum(d.mark.missed for d in diagnoses),
            'Extra root causes named': sum(d.mark.extra for d in diagnoses),
            'Right fault type, wrong location': sum(d.mark.right_type_only for d in diagnoses),
            'Right location, wrong fault type': sum(d.mark.right_node_only for d in diagnoses),
            'Fallbacks': sum(d.fallback for d in diagnoses),
            'Setup reruns': trials.reruns.count((name, variant)),
            'Diagnoses that called the LLM': len(used),
            'Seconds, median / maximum': _spread(used, 'time_s'),
            'Tokens, median / maximum': _spread(used, 'tokens'),
            'Tool calls, median / maximum': _spread(used, 'tool_calls'),
        }
        if name == 'reference':
            column['Dollars, median / maximum'] = _spread(used, 'dollars')
            column['Dollars, total'] = _number(sum(u['dollars'] for u in used))
        columns.append(column)
    rows = [[row, *(str(column[row]) for column in columns)] for row in columns[0]]
    return [f'## Secondary numbers: {RUN_TITLES[name]}', '', *_table(['Count', *variants], rows),
            '', 'Counts are over single diagnoses, and none is used in the decision. The two '
            '"right, wrong" rows count missed root causes. Time, tokens and tool calls cover only '
            'diagnoses that called the LLM.']


def _spread(used, field):
    values = [u[field] for u in used]
    return f'{_number(median(values))} / {_number(max(values))}' if values else '-'


def _number(value):
    return f'{round(value, 2):.2f}'.rstrip('0').rstrip('.')


def _discarded(trials):
    lines = ['## Discarded trials', '']
    if not trials.discarded:
        return lines + ['None.']
    reasons = {}
    for scenario, reason in trials.discarded:
        reasons.setdefault(scenario, Counter())[reason] += 1
    return lines + _table(['Scenario', 'Trials', 'Reasons'], [
        [s, str(sum(counts.values())), '; '.join(f'{r} ({n})' for r, n in counts.items())]
        for s, counts in reasons.items()])


def _table(header, rows):
    return [f'| {" | ".join(row)} |' for row in [header, ['---'] * len(header), *rows]]
