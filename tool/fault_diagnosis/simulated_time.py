"""
Whether a frame's stamps may be in simulated time, so that nobody can tell how old they are.

Simulated time comes from /clock, but one node that uses it doesn't put the whole system in
simulated time. So this is decided for each frame.
"""
from fault_diagnosis.blind_spots import seen_endpoints
from fault_diagnosis.dataflow import CLOCK_TOPIC, find_path, node
from fault_diagnosis.frames import heard_frames, usual_stamp_gap_s

# Stamps further than this from when they were sent are taken to be in simulated time.
MAX_STAMP_GAP_S = 24 * 60 * 60


def why_age_unknown(expected, recording, links):
    """
    Return why the age of a frame that arrived can't be judged, or None if it can.

    `expected` is the frame in the manifest, and `links` are those between nodes, topics and
    frames at any time during the window.
    """
    clock_users = _nodes_on(recording, CLOCK_TOPIC)
    if not clock_users:
        return None
    reason = _why_simulated(expected, recording, links, clock_users)
    return f'{reason}, so the age of a stamp is unknown' if reason else None


def _why_simulated(expected, recording, links, clock_users):
    if None in clock_users:
        return f'an undiscovered node uses {CLOCK_TOPIC}'
    sender = _sender(expected, recording)
    if sender in clock_users:
        return f'{sender} uses {CLOCK_TOPIC}'
    if sender:
        for user in sorted(clock_users):
            if find_path(links, node(user), node(sender)):
                return f'{sender} depends on {user}, which uses {CLOCK_TOPIC}'
    if usual_stamp_gap_s(expected['child'], recording) > MAX_STAMP_GAP_S:
        return ('the stamps are more than a day from when they were sent, and something uses '
                f'{CLOCK_TOPIC}')
    if not sender:
        return f'something uses {CLOCK_TOPIC}, and it may be the unknown publisher of the frame'
    return None


def _sender(expected, recording):
    """
    Return the node that publishes a frame that arrived, or None if that isn't known.

    It is the one in the manifest, unless that has no publisher where the frame arrived.
    Without one in the manifest, it is the only node that publishes there.
    """
    senders = set()
    for topic in heard_frames(recording)[expected['child']]:
        senders |= _nodes_on(recording, topic, kinds=('publisher',))
    if 'publisher' in expected:
        return expected['publisher'] if expected['publisher'] in senders else None
    return senders.pop() if len(senders) == 1 else None


def _nodes_on(recording, topic, kinds=('publisher', 'subscriber')):
    """
    Return the nodes that used a topic at any time during the window.

    None is among them if the node of an endpoint was never discovered.
    """
    names = {}
    for e in seen_endpoints(recording):
        if e['topic'] == topic and e['kind'] in kinds:
            # An endpoint can appear before the name of its node does.
            names[e['gid']] = names.get(e['gid']) or e['node']
    return set(names.values())
