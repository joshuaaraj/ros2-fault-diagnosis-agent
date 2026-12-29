"""The scenario files must say what docs/benchmark/scenarios.md says."""
import re
from pathlib import Path

import pytest
import yaml

from scorer.scenarios import load_scenarios

BENCHMARK = Path(__file__).parents[1]
DOCUMENT = (BENCHMARK.parent / 'docs/benchmark/scenarios.md').read_text(encoding='utf-8')
SCENARIOS = load_scenarios(BENCHMARK / 'scenarios')
FAULTS = {
    'qos mismatch': 'qos_mismatch', 'wrong remap': 'wrong_remap', 'dead node': 'dead_node',
    'slow publisher': 'slow_publisher', 'stale tf': 'stale_tf',
}


def rows(group):
    """The table rows of one group's section, without the header."""
    section = DOCUMENT.split(f'## {group.capitalize()} scenarios')[1].split('\n## ')[0]
    return [[cell.strip() for cell in line.strip('|').split('|')]
            for line in section.splitlines() if re.match(r'\| [BHN]\d', line)]


def truth(scenario_id):
    return [(c['fault_type'], c['location'], c.get('topic'))
            for c in SCENARIOS[scenario_id]['root_causes']]


def test_every_scenario_has_a_file_in_its_group():
    documented = {row[0]: group for group in ('base', 'hard', 'healthy') for row in rows(group)}
    assert len(documented) == 22
    assert {s['id']: s['group'] for s in SCENARIOS.values()} == documented


@pytest.mark.parametrize('row', rows('base'), ids=lambda row: row[0])
def test_base_root_cause(row):
    scenario_id, fault, location, _ = row
    node, *topic = re.findall(r'`(.+?)`', location)
    assert truth(scenario_id) == [(FAULTS[fault.lower()], node, topic[0] if topic else None)]


@pytest.mark.parametrize('row', rows('hard'), ids=lambda row: row[0])
def test_hard_root_causes(row):
    # The prose names faults and nodes in order, but not always the topic.
    found = re.findall(r'(slow publisher|stale TF|wrong remap|dead node)', row[1], re.I)
    expected = [FAULTS[f.lower()] for f in found]
    actual = truth(row[0])
    assert [fault for fault, _, _ in actual] == expected
    if row[0] == 'H7':
        assert actual == [('wrong_remap', '/object_detector', None)]
        assert SCENARIOS['H7']['root_causes'][0]['also_accept'] == ['/vision_node']
        return
    prose = re.findall(r'(?:slow publisher|stale TF|dead node)(?: at| from|:) `(.+?)`',
                       row[1], re.I)
    assert [node for _, node, _ in actual] == prose


def test_topics_are_given_exactly_where_they_are_scored():
    published = {'/camera_driver': '/camera/image', '/object_detector': '/detections',
                 '/arm_controller': '/joint_states'}
    for scenario_id in SCENARIOS:
        for fault, node, topic in truth(scenario_id):
            if fault == 'slow_publisher':
                assert topic == published[node]
            elif fault != 'qos_mismatch':
                assert topic is None


def test_healthy_scenarios_have_no_root_cause():
    assert [truth(row[0]) for row in rows('healthy')] == [[]] * 4


def test_predictions():
    for scenario_id in SCENARIOS:
        predicted = SCENARIOS[scenario_id]['predicted']
        if scenario_id[0] == 'H':
            assert predicted['rules-only'] == 'wrong'
        else:
            assert predicted == {'rules-only': 'right', 'hybrid': 'right'}
    assert {row[0]: SCENARIOS[row[0]]['predicted']['hybrid'] for row in rows('hard')} == {
        row[0]: row[3].lower() for row in rows('hard')}


def test_the_other_endpoint_is_the_far_side_in_the_manifest():
    manifest = yaml.safe_load((BENCHMARK.parent / 'pipeline/manifest.yaml').read_text())
    causes = [c for s in SCENARIOS.values() for c in s['root_causes']
              if c['fault_type'] == 'qos_mismatch']
    assert len(causes) == 2
    for cause in causes:
        topic = manifest['topics'][cause['topic']]
        assert {cause['location'], cause['other_endpoint']} == {
            *topic['publishers'], *topic['subscribers']}
