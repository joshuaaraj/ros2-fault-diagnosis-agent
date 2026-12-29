"""Which answers are correct, and how the others are counted."""
import pytest
from conftest import DONT_KNOW, NO_ANSWER, NOTHING, SCENARIOS, WRONG, answer, cause, right

GRID = 'Every scenario'
COUNTS = 'Secondary numbers: local model'

QOS = cause('qos_mismatch', '/object_detector', '/camera/image')
SLOW_CAMERA = cause('slow_publisher', '/camera_driver', '/camera/image')
SLOW_DETECTOR = cause('slow_publisher', '/object_detector', '/detections')
STALE = cause('stale_tf', '/object_detector')
REMAP = cause('wrong_remap', '/object_detector', '/camera/image')


@pytest.mark.parametrize('scenario, given, marked', [
    ('B1', answer(QOS), '5/5 right'),
    ('B1', answer(cause('qos_mismatch', '/camera_driver', '/camera/image')), '0/5 wrong'),
    ('B1', answer(cause('qos_mismatch', '/object_detector', '/detections')), '0/5 wrong'),
    ('B1', answer(cause('wrong_remap', '/object_detector', '/camera/image')), '0/5 wrong'),
    ('B7', answer(SLOW_CAMERA), '5/5 right'),
    ('B7', answer(cause('slow_publisher', '/camera_driver', '/detections')), '0/5 wrong'),
    ('B7', answer(cause('slow_publisher', '/object_detector', '/camera/image')), '0/5 wrong'),
    # The topic isn't scored for these three faults.
    ('B3', answer(REMAP), '5/5 right'),
    ('B3', answer(cause('wrong_remap', '/arm_controller')), '0/5 wrong'),
    ('B5', answer(cause('dead_node', '/camera_driver', '/camera/image')), '5/5 right'),
    ('B5', answer(cause('dead_node', '/grasp_planner')), '0/5 wrong'),
    ('B9', answer(cause('stale_tf', '/object_detector', '/tf')), '5/5 right'),
    ('B9', answer(cause('stale_tf', '/robot_state_publisher')), '0/5 wrong'),
    # Entries that match on the scored fields are one cause.
    ('B10', answer(*[cause('stale_tf', '/robot_state_publisher', f'/{i}') for i in range(9)]),
     '5/5 right'),
    ('B5', answer(WRONG['root_causes'][0], WRONG['root_causes'][0]), '0/5 wrong'),
    # Both names in H7 identify the same node.
    ('H7', answer(cause('wrong_remap', '/object_detector')), '5/5 right'),
    ('H7', answer(cause('wrong_remap', '/vision_node')), '5/5 right'),
    ('H7', answer(cause('wrong_remap', '/object_detector'), cause('wrong_remap', '/vision_node')),
     '5/5 right'),
    ('B3', answer(cause('wrong_remap', '/vision_node')), '0/5 wrong'),
    # Every root cause and nothing else.
    ('H3', answer(SLOW_DETECTOR, SLOW_CAMERA), '5/5 right'),
    ('H3', answer(SLOW_CAMERA), '0/5 wrong'),
    ('B7', answer(SLOW_CAMERA, SLOW_DETECTOR), '0/5 wrong'),
    ('B7', answer(SLOW_CAMERA, outcome='partly diagnosed'), '5/5 right'),
    ('B7', answer(SLOW_DETECTOR, outcome='partly diagnosed'), '0/5 wrong'),
    ('B7', NOTHING, '0/5 wrong'),
    ('B7', DONT_KNOW, '0/5 wrong'),
    ('B7', NO_ANSWER, '0/5 wrong'),
    ('N1', NOTHING, '5/5 right'),
    ('N1', answer(outcome='no fault found, but checks incomplete'),
     '5/5 right (checks incomplete in 5)'),
    ('N1', DONT_KNOW, '0/5 wrong'),
    ('N1', NO_ANSWER, '0/5 wrong'),
    ('N1', WRONG, '0/5 wrong'),
    ('N1', answer(STALE, outcome='partly diagnosed'), '0/5 wrong'),
])
def test_answer(score, scenario, given, marked):
    result = score({(scenario, 'LLM-only'): given})
    assert result.tables[GRID][scenario]['LLM-only'] == marked


def everything():
    nodes = ['/camera_driver', '/object_detector', '/grasp_planner', '/arm_controller',
             '/robot_state_publisher']
    topics = ['/camera/image', '/detections', '/grasp_pose', '/joint_states']
    return answer(
        *(cause(f, n) for f in ('dead_node', 'wrong_remap', 'stale_tf') for n in nodes),
        *(cause(f, n, t) for f in ('qos_mismatch', 'slow_publisher')
          for n in nodes for t in topics))


def test_listing_everything_is_never_right(score):
    result = score({(s, 'LLM-only'): everything() for s in SCENARIOS})
    assert {row['LLM-only'] for row in result.tables[GRID].values()} == {'0/5 wrong'}
    assert result.tables[COUNTS]['Root causes missed']['LLM-only'] == '0'


def test_ways_of_being_wrong_are_counted_apart(score):
    result = score({
        ('B1', 'LLM-only'): [WRONG, NOTHING, DONT_KNOW, NO_ANSWER,
                             answer(outcome='no fault found, but checks incomplete')],
        ('N1', 'LLM-only'): [WRONG, NOTHING, DONT_KNOW, NO_ANSWER,
                             answer(outcome='no fault found, but checks incomplete')],
    })
    counted = {name: row['LLM-only'] for name, row in result.tables[COUNTS].items()}
    assert counted['Wrong diagnoses'] == '1'
    assert counted['Missed faults'] == '2'
    assert counted['False alarms'] == '1'
    assert counted['"I don\'t know"'] == '2'
    assert counted['"No answer"'] == '2'
    assert counted['"No fault found, but checks incomplete"'] == '2'
    assert counted['Root causes missed'] == '5'
    assert counted['Extra root causes named'] == '2'


def test_near_misses(score):
    result = score({('B7', 'LLM-only'): [
        answer(SLOW_DETECTOR),                                 # right type, wrong node
        answer(cause('slow_publisher', '/camera_driver', '/x')),  # right type, wrong topic
        answer(cause('dead_node', '/camera_driver')),          # right node, wrong type
        answer(cause('dead_node', '/grasp_planner')),          # neither
        answer(SLOW_CAMERA, SLOW_DETECTOR),                    # nothing missed
    ]})
    counted = result.tables[COUNTS]
    assert counted['Right fault type, wrong location']['LLM-only'] == '2'
    assert counted['Right location, wrong fault type']['LLM-only'] == '1'


def test_a_fallback_is_scored_on_its_answer_and_counted(score):
    fallback = {**right('B1'), 'fallback_reason': 'turn limit'}
    result = score({('B1', 'hybrid'): fallback,
                    ('B2', 'hybrid'): {**WRONG, 'fallback_reason': 'turn limit'}})
    assert result.tables[GRID]['B1']['hybrid'] == '5/5 right'
    assert result.tables[GRID]['B2']['hybrid'] == '0/5 wrong'
    assert result.tables[COUNTS]['Fallbacks']['hybrid'] == '10'
    assert result.tables[COUNTS]['Fallbacks']['LLM-only'] == '0'
