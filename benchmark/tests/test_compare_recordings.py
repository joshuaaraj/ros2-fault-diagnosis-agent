"""The leak review's comparison, through its command."""
import hashlib
import json

import pytest
from recordings import QOS, recording

from compare_recordings import main

LOG = '/rosout'


def logged(*texts, node='camera_driver', stamp=1):
    return {LOG: {'problem': None, 'messages': [[stamp, stamp, i, stamp] for i in
                                                range(len(texts))],
                  'logs': [[node, 20, text] for text in texts]}}


def changed(edit):
    content = json.loads(recording())
    edit(content)
    return recording(**content)


@pytest.fixture
def compare(tmp_path, capsys):
    """Save trials as {scenario: recordings}, and return what the command prints."""
    def compare(**scenarios):
        for scenario, contents in scenarios.items():
            folder = tmp_path / scenario
            (folder / 'recordings').mkdir(parents=True)
            entries = []
            for trial, content in enumerate(contents, 1):
                (folder / 'recordings' / f'{trial}.json').write_bytes(content)
                entries.append({'id': str(trial), 'scenario': scenario, 'trial': trial,
                                'sha256': hashlib.sha256(content).hexdigest()})
            (folder / 'trials.json').write_text(json.dumps({
                'trials_per_scenario': 5, 'recordings': entries, 'excluded_scenarios': [],
                'discarded_trials': [], 'setup_reruns': []}))
        code = main([str(tmp_path / s) for s in scenarios])
        printed = capsys.readouterr()
        assert code == 0, printed.err
        return printed.out
    return compare


def section(printed, scenario):
    return printed.split(f'## {scenario}\n')[1].split('\n## ')[0]


def test_a_recording_like_the_healthy_ones_has_no_difference(compare):
    assert 'No difference.' in section(compare(N1=[recording()], B7=[recording()]), 'B7')


def test_every_kind_of_difference_is_listed(compare):
    def edit(content):
        content['nodes'].remove('/grasp_planner')
        content['responding']['/camera_driver'] = False
        content['endpoints'].append({'kind': 'publisher', 'node': '/x', 'topic': '/new',
                                     'type': 'std_msgs/msg/Empty', 'qos': dict(QOS)})
        content['parameters'] = {'/camera_driver': {
            'frame_rate': {'value': 10.0, 'description': 'made slow'}}}
        content['topics'].update(logged('slowed down'))
    printed = section(compare(N1=[recording()], B7=[changed(edit)]), 'B7')
    for line in ('- gone: node /grasp_planner', '- new: /camera_driver does not answer',
                 '- gone: /camera_driver answers',
                 '- new: publisher /x on /new (std_msgs/msg/Empty), '
                 'reliability reliable, durability volatile',
                 '- new: parameter /camera_driver frame_rate = 10.0 (made slow)',
                 '- new: log camera_driver [20] slowed down'):
        assert line in printed.splitlines(), line


def test_what_varies_between_healthy_recordings_is_no_difference(compare):
    sometimes = changed(lambda content: content['topics'].update(logged('started')))
    printed = compare(N1=[sometimes, recording()], B7=[recording()], B8=[sometimes])
    assert 'No difference.' in section(printed, 'B7')
    assert 'No difference.' in section(printed, 'B8')


def test_numbers_in_log_texts_are_not_compared(compare):
    healthy, faulty = (changed(lambda content: content['topics'].update(logged(text)))
                       for text in ('cycle 1 in 9.98 s', 'cycle 12 in 10.1 s'))
    assert 'No difference.' in section(compare(N1=[healthy], B7=[faulty]), 'B7')


def test_a_difference_in_only_some_trials_says_so(compare):
    odd = changed(lambda content: content['nodes'].append('/x'))
    printed = section(compare(N1=[recording()], B7=[odd, recording()]), 'B7')
    assert '- new: node /x (1 of 2 recordings)' in printed.splitlines()


def test_a_number_in_a_name_is_compared(compare):
    healthy, faulty = (changed(lambda content: content['topics'].update(logged(text)))
                       for text in ('panda_link1 is 2.04 s old', 'panda_link2 is 2.1 s old'))
    assert 'panda_link2 is # s old' in section(compare(N1=[healthy], B7=[faulty]), 'B7')


@pytest.mark.parametrize(
    'text', ['injected', 'Fault', 'benchmark', 'the scenario', 'run B7', 'run_b7'])
def test_a_telling_word_is_found_anywhere(compare, text):
    odd = changed(lambda content: content['topics'].update(logged(f'a {text} b')))
    assert f'a {text} b' in section(compare(N1=[odd], B7=[recording()]), 'Telling words')


def test_harmless_words_are_not_telling(compare):
    odd = changed(lambda content: content['topics'].update(logged('default', 'b1ab1', 'aB7')))
    assert 'None.' in section(compare(N1=[odd], B7=[recording()]), 'Telling words')


def test_without_a_healthy_recording_nothing_can_be_compared(tmp_path, capsys):
    (tmp_path / 'trials.json').write_text(json.dumps({
        'trials_per_scenario': 5, 'recordings': [], 'excluded_scenarios': [],
        'discarded_trials': [], 'setup_reruns': []}))
    assert main([str(tmp_path)]) == 2
    assert 'no recording of N1' in capsys.readouterr().err


def test_a_damaged_recording_is_an_error(compare, tmp_path, capsys):
    compare(N1=[recording()])
    (tmp_path / 'N1/recordings/1.json').write_text('{')
    assert main([str(tmp_path / 'N1')]) == 2
    assert 'damaged' in capsys.readouterr().err
