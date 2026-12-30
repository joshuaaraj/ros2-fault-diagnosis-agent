"""Small recordings of the pipeline: a healthy one, and one with each scenario's injected change."""
import json

WINDOW_S = 15
START_NS = 1_800_000_000 * 10**9
QOS = {'reliability': 'reliable', 'durability': 'volatile'}
BEST_EFFORT = {**QOS, 'reliability': 'best_effort'}
NODES = ['/arm_controller', '/camera_driver', '/grasp_planner', '/object_detector',
         '/robot_state_publisher']

_made = 0


def recording(**changes):
    """A new recording as bytes, healthy apart from the changes. No two are the same."""
    global _made
    _made += 1
    return json.dumps({**_healthy(), 'started_at': _made, **changes}).encode()


def injected(scenario):
    content = _healthy()
    CHANGES.get(scenario, lambda content: None)(content)
    return recording(**content)


def _healthy():
    return {
        'window_start_ns': START_NS, 'window_s': WINDOW_S, 'nodes': list(NODES),
        'responding': {node: True for node in NODES},
        'endpoints': [
            _endpoint('publisher', '/camera_driver', '/camera/image', BEST_EFFORT),
            _endpoint('subscriber', '/object_detector', '/camera/image', BEST_EFFORT),
            _endpoint('publisher', '/object_detector', '/detections'),
            _endpoint('subscriber', '/grasp_planner', '/detections'),
            _endpoint('publisher', '/grasp_planner', '/grasp_pose'),
            _endpoint('subscriber', '/arm_controller', '/grasp_pose'),
            _endpoint('publisher', '/arm_controller', '/joint_states'),
        ],
        'topics': {'/camera/image': _messages(30), '/detections': _messages(30),
                   '/joint_states': _messages(50), '/tf': _tf(50)},
    }


def _endpoint(kind, node, topic, qos=QOS):
    return {'kind': kind, 'node': node, 'topic': topic, 'qos': dict(qos)}


def _messages(hz, late_s=0):
    """What is heard from 1 s before the window to 1 s after it, stamped this late."""
    times = [START_NS + round((i / hz - 1) * 1e9) for i in range(round((WINDOW_S + 2) * hz))]
    return {'problem': None, 'messages': [[t + 10**6, t, i + 1000, t - late_s * 10**9]
                                          for i, t in enumerate(times)]}


def _tf(hz, object_hz=30, object_late_s=0):
    """The arm's frames at this rate, between those of the object."""
    sent = [(m, child) for rate, child, late_s in (
                (hz, 'panda_link1', 0), (object_hz, 'object', object_late_s))
            for m in _messages(rate, late_s)['messages']]
    sent.sort(key=lambda pair: pair[0][1])
    return {'problem': None, 'messages': [m for m, _ in sent],
            'transforms': [[['parent', child, m[3], [0, 0, 0], [0, 0, 0, 1]]]
                           for m, child in sent]}


def _subscriber(content, node, topic):
    (found,) = [e for e in content['endpoints']
                if (e['kind'], e['node'], e['topic']) == ('subscriber', node, topic)]
    return found


def _qos(node, topic, **policy):
    return lambda content: _subscriber(content, node, topic)['qos'].update(policy)


def _remap(node, topic, other):
    return lambda content: _subscriber(content, node, topic).update(topic=other)


def _rate(topic, hz):
    return _topics({topic: _messages(hz)})


def _topics(changed):
    return lambda content: content['topics'].update(changed)


def _without(node):
    return lambda content: content['nodes'].remove(node)


def _hung_camera(content):
    content['responding']['/camera_driver'] = False
    for topic in ('/camera/image', '/detections'):
        content['topics'][topic]['messages'] = []


def _renamed_detector(content):
    content['nodes'][content['nodes'].index('/object_detector')] = '/vision_node'
    for e in content['endpoints']:
        if e['node'] == '/object_detector':
            e['node'] = '/vision_node'


def _monitor(content):
    content['nodes'].append('/image_monitor')
    content['endpoints'].append(_endpoint('publisher', '/image_monitor', '/image_stats'))


CHANGES = {
    'B1': _qos('/object_detector', '/camera/image', reliability='reliable'),
    'B2': _qos('/arm_controller', '/grasp_pose', durability='transient_local'),
    'B3': _remap('/object_detector', '/camera/image', '/camera/image_raw'),
    'B4': _remap('/arm_controller', '/grasp_pose', '/target_pose'),
    'B5': _without('/camera_driver'),
    'B6': _without('/grasp_planner'),
    'B7': _rate('/camera/image', 10),
    'B8': _rate('/joint_states', 10),
    'B9': _topics({'/tf': _tf(50, object_late_s=2)}),
    'B10': _topics({'/tf': _tf(0.2)}),
    'H1': _topics({'/joint_states': _messages(50, late_s=2)}),
    'H2': _topics({'/camera/image': _messages(30, late_s=2)}),
    'H3': _topics({'/camera/image': _messages(15), '/detections': _messages(5),
                   '/tf': _tf(50, object_hz=5)}),
    'H4': _topics({'/camera/image': _messages(15), '/detections': _messages(15),
                   '/tf': _tf(50, object_hz=15, object_late_s=2)}),
    'H5': _topics({'/joint_states': _messages(10), '/tf': _tf(0.2)}),
    'H6': _rate('/joint_states', 1),
    'H7': _renamed_detector,
    'H8': _hung_camera,
    'N2': _monitor,
    'N3': _qos('/grasp_planner', '/detections', reliability='best_effort'),
    'N4': _rate('/camera/image', 27),
}
