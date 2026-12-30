"""Votes, the decision rule, the reference model, and what is said about missing reports."""
import pytest
from conftest import DONT_KNOW, FAULTY, NOTHING, WRONG, answer, cause, recording_id, right

GRID = 'Every scenario'
GROUPS = 'Scenarios right per group'
REFERENCE = 'Reference model'
NO_MANIFEST = 'Without a manifest'
HELPED = 'The LLM helped on this benchmark.'
WORSE = 'The LLM made diagnosis worse on this benchmark.'
NO_WINS = 'No detectable difference: the LLM fixed none of the scenarios the rules got wrong.'
STRONGER = 'A stronger model appears to do better here.'
NOT_THE_LIMIT = 'We saw no sign that model strength was the limit.'
SENTENCES = (HELPED, WORSE, 'No detectable difference', STRONGER, NOT_THE_LIMIT)


def wins_and_losses(wins, losses):
    """Answers in which the hybrid wins and loses that many scenarios, from H8 backwards."""
    scenarios = FAULTY[::-1]
    return {**{(s, 'rules-only'): WRONG for s in scenarios[:wins]},
            **{(s, 'hybrid'): WRONG for s in scenarios[wins:wins + losses]}}


def result_of(printed):
    """The predicted result is printed too, so look only at the measured one."""
    return printed.split('## Result\n')[1].split('\n## ')[0].split('Predicted:')[0]


@pytest.mark.parametrize('trials, correct, shown', [
    (5, 5, '5/5 right'), (5, 3, '3/5 right'), (5, 2, '2/5 wrong'), (5, 0, '0/5 wrong'),
    (3, 3, '3/3 right'), (3, 2, '2/3 right'), (3, 1, '1/3 wrong'), (3, 0, '0/3 wrong'),
])
def test_majority(score, trials, correct, shown):
    given = [right('B4')] * correct + [DONT_KNOW] * (trials - correct)
    result = score({('B4', 'LLM-only'): given}, trials=trials)
    assert result.tables[GRID]['B4']['LLM-only'] == shown


@pytest.mark.parametrize('wins, losses, p, sentence', [
    (4, 0, '0.125', 'No detectable difference: 4 wins and 0 losses for the LLM.'),
    (5, 0, '0.063', 'No detectable difference: 5 wins and 0 losses for the LLM.'),
    (6, 0, '0.031', HELPED),
    (7, 1, '0.070', 'No detectable difference: 7 wins and 1 loss for the LLM.'),
    (8, 1, '0.039', HELPED),
    (0, 6, '0.031', WORSE),
    (1, 8, '0.039', WORSE),
    (1, 1, '1.000', 'No detectable difference: 1 win and 1 loss for the LLM.'),
    (0, 5, '0.063', NO_WINS),
    (0, 0, '1.000', NO_WINS),
])
def test_decision_rule(score, wins, losses, p, sentence):
    result = score(wins_and_losses(wins, losses))
    assert result.code == 0
    printed = result_of(result.out)
    assert f'> {sentence}\n' in printed
    assert f'p = {p}' in printed
    assert sum(s in printed for s in SENTENCES) == 1


def test_a_win_is_a_majority_and_not_a_single_trial(score):
    result = score({('H1', 'rules-only'): [right('H1')] * 3 + [WRONG] * 2})
    assert NO_WINS in result_of(result.out)


def test_if_the_llm_helped_the_result_says_where(score):
    result = score(wins_and_losses(9, 0))
    assert 'The wins came from 1 base and 8 hard scenarios.' in result_of(result.out)


def test_healthy_scenarios_are_not_wins(score):
    result = score({('N1', 'rules-only'): WRONG, ('N2', 'rules-only'): WRONG})
    assert NO_WINS in result_of(result.out)


def test_groups_with_intervals_and_predictions(score):
    result = score({**{(f'H{i}', 'rules-only'): WRONG for i in range(1, 9)},
                    **{(f'H{i}', 'hybrid'): WRONG for i in (1, 3, 4, 5, 6)}})
    table = result.tables[GROUPS]
    assert table['base']['rules-only'] == '10 of 10 (72-100%)'
    assert table['healthy']['LLM-only'] == '4 of 4 (51-100%)'
    assert table['hard']['rules-only'] == '0 of 8 (0-32%)'
    assert table['hard']['hybrid'] == '3 of 8 (14-69%)'
    assert (table['hard']['rules-only predicted'], table['hard']['hybrid predicted']) == (
        '0 of 8', '4 of 8')


def test_predictions_beside_results_including_wrong_ones(score):
    result = score({('B1', 'hybrid'): WRONG, ('H1', 'rules-only'): WRONG})
    grid = result.tables[GRID]
    assert grid['B1']['hybrid'] == '0/5 wrong'
    assert grid['B1']['hybrid predicted'] == '**right (prediction wrong)**'
    assert grid['B1']['rules-only predicted'] == 'right'
    assert grid['H1']['rules-only predicted'] == 'wrong'
    assert grid['H2']['rules-only predicted'] == '**wrong (prediction wrong)**'
    assert ('Predicted: No detectable difference: 4 wins and 0 losses for the LLM. (p = 0.125)'
            in result.out)


def test_llm_only_is_compared_without_a_test(score):
    result = score({('B1', 'LLM-only'): WRONG, ('H1', 'rules-only'): WRONG,
                    ('H2', 'rules-only'): WRONG})
    assert 'LLM-only against rules-only: 2 wins, 1 loss.' in result.out
    assert 'LLM-only against hybrid: 0 wins, 1 loss.' in result.out


def without(scenario, trial=None):
    def edit(log):
        log['recordings'] = [r for r in log['recordings'] if r['scenario'] != scenario
                             or trial not in (None, r['trial'])]
    return edit


def test_a_missing_report_means_no_result_sentence(score):
    result = score({**wins_and_losses(6, 0),
                    ('B2', 'hybrid'): [right('B2')] * 3 + [None, right('B2')]}, reference={})
    assert result.code == 0
    assert not any(s in result_of(result.out) for s in SENTENCES)
    assert 'p =' not in result_of(result.out)
    assert STRONGER not in result.out and NOT_THE_LIMIT not in result.out
    assert '- B2 trial 4: no hybrid report' in result.out
    assert result.tables[GRID]['B2']['hybrid'] == '4/4 incomplete'
    assert result.tables[GROUPS]['base']['hybrid'] == '9 of 9 (70-100%)'


def test_a_missing_recording_or_scenario_is_named(score, tmp_path):
    def edit(log):
        without('N3')(log)
        without('B1', 2)(log)

    gone = {('N3', v): [None] * 5 for v in ('rules-only', 'hybrid', 'LLM-only')}
    gone |= {('B1', v): [right('B1'), None, *[right('B1')] * 3]
             for v in ('rules-only', 'hybrid', 'LLM-only')}
    result = score(gone, edit_trials=edit)
    assert not any(s in result_of(result.out) for s in SENTENCES)
    assert '- N3: no recordings' in result.out
    assert '- B1 trial 2: no recording' in result.out
    assert result.tables[GRID]['N3']['hybrid'] == '0/0 incomplete'


def excluding(*scenarios):
    def edit(log):
        log['excluded_scenarios'] = [{'scenario': s, 'reason': 'cut for time'} for s in scenarios]
    return edit


def test_an_excluded_scenario_leaves_a_result_sentence(score):
    def edit(log):
        without('H5')(log)
        excluding('H5')(log)

    gone = {('H5', v): [None] * 5 for v in ('rules-only', 'hybrid', 'LLM-only')}
    result = score({**wins_and_losses(2, 0), **gone}, edit_trials=edit)
    printed = result_of(result.out)
    assert '> No detectable difference: 2 wins and 0 losses for the LLM.' in printed
    assert 'on 17 of the 18 base and hard scenarios' in printed
    assert '- H5: cut for time' in printed
    assert '## Missing' not in result.out
    assert result.tables[GRID]['H5']['hybrid'] == 'excluded'
    assert result.tables[GRID]['H5']['hybrid predicted'] == 'wrong'
    assert result.tables[GROUPS]['hard']['LLM-only'] == '7 of 7 (65-100%)'
    assert result.tables[GROUPS]['hard']['hybrid predicted'] == '4 of 8'


def test_an_excluded_scenario_is_not_scored_even_if_it_has_reports(score):
    # Six wins without H8, which would be the seventh.
    result = score(wins_and_losses(7, 0), reference={}, no_manifest={},
                   edit_trials=excluding('H8', 'B1'))
    assert '6 wins (H2, H3, H4, H5, H6, H7), 0 losses' in result_of(result.out)
    assert result.tables['Secondary numbers: local model']['Diagnoses']['hybrid'] == '100'
    assert 'B1' not in result.tables[NO_MANIFEST]
    assert 'counts only: 16 of 18 hybrid runs' in result.out
    assert 'No report:' not in result.out


def test_excluding_one_scenario_does_not_hide_another_that_is_missing(score):
    gone = {('B2', v): [None] * 5 for v in ('rules-only', 'hybrid', 'LLM-only')}
    result = score(gone, edit_trials=lambda log: (without('B2')(log), excluding('H5')(log)))
    assert not any(s in result_of(result.out) for s in SENTENCES)
    assert '- B2: no recordings' in result.out


def hybrid(scenarios, given=WRONG):
    return {(s, 'hybrid'): given for s in scenarios}


HARD = [f'H{i}' for i in range(1, 9)]


@pytest.mark.parametrize('local_wrong, reference_wrong, sentence', [
    (3, 0, STRONGER), (4, 1, STRONGER), (2, 0, NOT_THE_LIMIT), (0, 0, NOT_THE_LIMIT),
    (0, 5, NOT_THE_LIMIT),
])
def test_reference_sentence(score, local_wrong, reference_wrong, sentence):
    result = score(hybrid(HARD[:local_wrong]), hybrid(HARD[:reference_wrong]))
    assert f'> {sentence}\n' in result.out
    assert (STRONGER in result.out) != (NOT_THE_LIMIT in result.out)
    assert 'Suggestive only' in result.out


def test_the_reference_is_compared_on_the_first_recording_only(score):
    # Locally right by majority, but wrong on the recording that the reference model also had.
    local = {(s, 'hybrid'): [WRONG, *[right(s)] * 4] for s in HARD[:3]}
    result = score({**local, ('H1', 'rules-only'): [WRONG, *[right('H1')] * 4]}, reference={})
    assert STRONGER in result.out
    assert 'Net wins over the rules: local 0 - 2 = -2, reference 1 - 0 = 1.' in result.out
    assert result.tables[REFERENCE]['hard'] == {
        'Group': 'hard', 'rules-only': '7 of 8', 'local hybrid': '5 of 8',
        'reference hybrid': '8 of 8', 'local LLM-only': '8 of 8', 'reference LLM-only': '8 of 8'}


def test_with_fewer_than_18_hybrid_runs_only_counts(score):
    result = score(hybrid(HARD), {('H8', 'hybrid'): [None]})
    assert 'counts only: 17 of 18 hybrid runs' in result.out
    assert STRONGER not in result.out and NOT_THE_LIMIT not in result.out
    assert result.tables[REFERENCE]['hard']['reference hybrid'] == '7 of 7'
    assert 'No report: H8 hybrid.' in result.out


def test_llm_only_reference_runs_can_be_cut(score):
    result = score({}, {(s, 'LLM-only'): [None] for s in FAULTY})
    assert NOT_THE_LIMIT in result.out
    assert result.tables[REFERENCE]['base']['reference LLM-only'] == '0 of 0'


def test_without_a_manifest_either_endpoint_is_accepted(score):
    camera = answer(cause('qos_mismatch', '/camera_driver', '/camera/image'))
    other_topic = answer(cause('qos_mismatch', '/grasp_planner', '/detections'))
    result = score({}, no_manifest={
        ('B1', 'rules-only'): camera, ('B2', 'hybrid'): other_topic,
        ('B7', 'LLM-only'): answer(cause('slow_publisher', '/object_detector', '/camera/image')),
        ('N1', 'LLM-only'): [None]})
    table = result.tables[NO_MANIFEST]
    assert table['B1'] == {
        'Scenario': 'B1', 'rules-only': 'right', 'hybrid': 'right', 'LLM-only': 'right'}
    assert table['B2']['hybrid'] == 'wrong'
    assert table['B7']['LLM-only'] == 'wrong'
    assert table['N1']['LLM-only'] == 'no report'
    assert 'No report: N1 LLM-only.' in result.out
    assert table['base'] == {
        'Scenario': 'base', 'rules-only': '10 of 10', 'hybrid': '9 of 10', 'LLM-only': '9 of 10'}
    assert table['healthy']['LLM-only'] == '3 of 3'
    assert NO_WINS in result_of(result.out)


CAMERA, DETECTOR = '/camera_driver', '/object_detector'


@pytest.mark.parametrize('locations, marked', [
    ([[CAMERA, DETECTOR]], 'right'),
    ([[DETECTOR, CAMERA]], 'right'),
    ([DETECTOR], 'right'),
    ([DETECTOR, DETECTOR], 'right'),
    # Two causes claim two faults, but there is only one.
    ([CAMERA, DETECTOR], 'wrong'),
    ([[CAMERA, DETECTOR], DETECTOR], 'wrong'),
    ([['/grasp_planner', DETECTOR]], 'wrong'),
])
def test_without_a_manifest_one_cause_may_name_both_endpoints(score, locations, marked):
    given = answer(*(cause('qos_mismatch', at, '/camera/image') for at in locations))
    result = score({}, no_manifest={('B1', 'hybrid'): given})
    assert result.tables[NO_MANIFEST]['B1']['hybrid'] == marked


def test_with_a_manifest_naming_both_endpoints_is_wrong(score):
    both = answer(cause('qos_mismatch', [CAMERA, DETECTOR], '/camera/image'))
    result = score({('B1', 'hybrid'): both})
    assert result.tables[GRID]['B1']['hybrid'] == '0/5 wrong'
    counted = result.tables['Secondary numbers: local model']
    assert counted['Right fault type, wrong location']['hybrid'] == '5'


def test_usage_reruns_and_discarded_trials(score):
    def llm(run, scenario, variant, trial, report):
        if variant != 'rules-only' and scenario == 'B1':
            report['llm'] = {'time_s': 10.0 * trial, 'tokens': 1000 * trial,
                             'tool_calls': trial, 'dollars': 0.5}

    def log(log):
        log['discarded_trials'] = [{'scenario': 'B5', 'reason': 'camera still alive'}] * 2
        log['setup_reruns'] = [{'run': 'local', 'variant': 'hybrid'}] * 3

    result = score({}, reference={}, edit_report=llm, edit_trials=log)
    local = result.tables['Secondary numbers: local model']
    assert local['Seconds, median / maximum']['hybrid'] == '30 / 50'
    assert local['Tokens, median / maximum']['hybrid'] == '3000 / 5000'
    assert local['Tool calls, median / maximum']['hybrid'] == '3 / 5'
    assert local['Diagnoses that called the LLM']['hybrid'] == '5'
    assert local['Seconds, median / maximum']['rules-only'] == '-'
    assert local['Setup reruns']['hybrid'] == '3'
    assert local['Setup reruns']['LLM-only'] == '0'
    assert 'Dollars, total' not in local
    reference = result.tables['Secondary numbers: reference model']
    assert reference['Dollars, median / maximum']['hybrid'] == '0.5 / 0.5'
    assert reference['Dollars, total']['hybrid'] == '0.5'
    assert result.tables['Discarded trials']['B5']['Reasons'] == 'camera still alive (2)'


@pytest.mark.parametrize('edit, message', [
    (lambda r: r['answer'].update(outcome='diagnosed'), "outcome 'diagnosed' with 0 root causes"),
    (lambda r: r['answer'].update(root_causes=[cause('typo', '/x')], outcome='diagnosed'),
     'unknown fault type typo'),
    (lambda r: r['answer'].update(root_causes=[cause('dead_node', ['/x', '/y'])],
                                  outcome='diagnosed'), 'one node as its location'),
    (lambda r: r['answer'].update(root_causes=[cause('qos_mismatch', ['/x'], '/t')],
                                  outcome='diagnosed'), 'or both nodes of a QoS mismatch'),
    (lambda r: r.update(variant='other'), 'unknown variant other'),
    (lambda r: r['recording'].update(sha256='0'), 'not in the trial log'),
    (lambda r: r['recording'].update(sha256=recording_id('N1', 2)), 'a second hybrid report'),
    (lambda r: r.update(manifest=None), 'made without a manifest'),
    (lambda r: r.update(llm={'time_s': 1}), 'no \'tokens\' field'),
    (lambda r: r.pop('answer'), "no 'answer' field"),
])
def test_a_report_that_cannot_be_scored_stops_the_command(score, edit, message):
    def edit_one(run, scenario, variant, trial, report):
        if (scenario, variant, trial) == ('N1', 'hybrid', 1):
            edit(report)

    result = score({('N1', 'hybrid'): [dict(NOTHING) for _ in range(5)]}, edit_report=edit_one)
    assert (result.code, result.out) == (2, '')
    assert message in result.err


@pytest.mark.parametrize('edit, message', [
    (lambda log: log.update(trials_per_scenario=4), 'must be 5 or 3, not 4'),
    (lambda log: log['recordings'].append(log['recordings'][0]), 'listed twice'),
    (lambda log: log['recordings'][0].update(scenario='B99'), 'unknown scenario B99'),
    (lambda log: log['recordings'][0].update(trial=6), 'B1 has a trial 6, but 5 are planned'),
    (lambda log: log.pop('discarded_trials'), "no 'discarded_trials' field"),
    (excluding('B99'), 'unknown scenario B99'),
    (excluding('H5', 'H5'), 'H5 is excluded twice'),
])
def test_a_trial_log_that_cannot_be_used_stops_the_command(score, edit, message):
    result = score({}, edit_trials=edit)
    assert (result.code, result.out) == (2, '')
    assert message in result.err


def test_without_a_manifest_a_dead_node_may_have_no_name(score):
    """The tool then knows only the topic that lacks a publisher, which is not the node."""
    nameless = answer(cause('dead_node', None, '/camera/image'))
    result = score(no_manifest={('B5', 'rules-only'): nameless, ('N1', 'hybrid'): nameless})
    assert result.code == 0, result.err
    assert result.tables[NO_MANIFEST]['B5']['rules-only'] == 'wrong'
    assert result.tables[NO_MANIFEST]['N1']['hybrid'] == 'wrong'
    counts = result.tables['Secondary numbers: without a manifest']
    assert counts['Wrong diagnoses']['rules-only'] == '1'
    assert counts['Right fault type, wrong location']['rules-only'] == '1'
    assert counts['False alarms']['hybrid'] == '1'


def test_with_a_manifest_every_dead_node_has_a_name(score):
    result = score({('B5', 'LLM-only'): answer(cause('dead_node', None, '/camera/image'))})
    assert result.code == 2
    assert 'one node as its location' in result.err
