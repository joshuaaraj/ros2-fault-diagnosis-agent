"""Shot 5, which needs neither Docker nor a display. The other shots are in live_tests/."""
import subprocess
import sys
from pathlib import Path

FILM = Path(__file__).parents[1]
RESULTS = FILM.parent / 'docs' / 'benchmark' / 'results' / 'results.md'


def test_shot_5_shows_both_wrong_answers_the_fallback_and_the_published_scores():
    result = subprocess.run([sys.executable, FILM / 'shot.py', '5'],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    lines = [' '.join(line.split()) for line in result.stdout.splitlines()]

    assert 'Truth stale_tf at /arm_controller' in lines
    assert 'rules-only stale_tf at /robot_state_publisher wrong diagnosis' in lines
    hybrid = lines.index('hybrid stale_tf at /robot_state_publisher wrong diagnosis')
    assert lines[hybrid + 1:hybrid + 3] == [
        "Fell back to the rules' answer:", 'a reply of the LLM was cut off after 4096 tokens']

    assert 'base 10 of 10 9 of 10' in lines
    assert 'hard 1 of 8 1 of 8' in lines
    assert 'healthy 4 of 4 4 of 4' in lines
    sentence = ('No detectable difference: the LLM fixed none of the scenarios '
                'the rules got wrong.')
    assert f'> {sentence}' in RESULTS.read_text().splitlines()
    assert sentence in ' '.join(lines)
    # It has to be readable beside RViz.
    assert max(map(len, result.stdout.splitlines())) <= 80
