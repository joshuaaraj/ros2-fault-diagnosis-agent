"""Which takes of the video are refused, and its captions. Needs neither Docker nor a display."""
import json
import sys
from pathlib import Path

import pytest

FILM = Path(__file__).parents[1]
sys.path.insert(0, str(FILM))

from shot import ShotError  # noqa: E402
from video import CLIPS, check_diagnosis, check_private, check_scores, wrap  # noqa: E402

DETECTOR = {'fault_type': 'wrong_remap', 'location': '/object_detector', 'topic': '/camera/image'}
PLANNER = {'fault_type': 'dead_node', 'location': '/grasp_planner', 'topic': None}


def printed(folder, causes, failed=4):
    report = folder / 'runs' / 'diagnoses' / 'x' / 'report.json'
    report.parent.mkdir(parents=True)
    report.write_text(json.dumps({'answer': {'root_causes': causes}}))
    return f'Checks: {failed} failed, 47 passed\nSaved runs/diagnoses/x/report.json\n'


def test_a_diagnosis_of_the_injected_fault_alone_is_kept(tmp_path):
    check_diagnosis(printed(tmp_path, [DETECTOR]), tmp_path)


@pytest.mark.parametrize('causes, failed', [
    ([DETECTOR], 5),
    ([DETECTOR], 14),
    ([], 4),
    ([PLANNER], 4),
    ([DETECTOR, PLANNER], 4),
    ([{**DETECTOR, 'topic': '/grasp_pose'}], 4),
])
def test_any_other_diagnosis_is_refused(tmp_path, causes, failed):
    with pytest.raises(ShotError):
        check_diagnosis(printed(tmp_path, causes, failed), tmp_path)


def test_a_diagnosis_without_a_report_is_refused(tmp_path):
    with pytest.raises(ShotError):
        check_diagnosis('Recording for 15 s\n', tmp_path)


def test_private_names_are_refused_but_not_as_part_of_a_word():
    private = 'ann', 'annes-laptop', '/home/ann'
    check_private('the planner cannot plan', private)
    for line in 'by ann', 'by Ann', '/home/ann/x', 'on annes-laptop':
        with pytest.raises(ShotError):
            check_private(line, private)


ANSWERS = 'a reply of the LLM was cut off after 4096 tokens\n'
SCORES = 'the LLM fixed none of the scenarios the rules got\n  wrong.\n'


def test_shot_5_is_refused_if_its_captions_no_longer_fit():
    check_scores(ANSWERS + SCORES)
    for printed in ANSWERS, SCORES:
        with pytest.raises(ShotError):
            check_scores(printed)


def test_long_lines_break_between_words_and_keep_their_indentation():
    assert wrap('  M7: subscribes to /camera/image_raw\n', 24) == (
        '  M7: subscribes to\n  /camera/image_raw\n')
    assert wrap('  a   b\n', 24) == '  a   b\n'


def test_the_readme_lists_the_captions_in_order():
    readme = (FILM / 'README.md').read_text(encoding='utf-8')
    places = [readme.index(f'"{caption}"') for caption in dict.fromkeys(c.caption for c in CLIPS)]
    assert places == sorted(places)
