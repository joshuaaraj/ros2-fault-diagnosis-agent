"""What a recording can't show, so that what is missing from it isn't mistaken for a fault."""
from fault_diagnosis.dataflow import ROS_TOPICS

NOTHING_RECEIVED = 'no messages were received on any topic, although publishers are listed'
NAMELESS = 'the graph shows publishers and subscribers, but not which nodes they belong to'
SIMULATED_TIME = 'the system uses simulated time, so the age of a stamp is unknown'


def seen_endpoints(recording):
    """Return every endpoint that was there at any time during the window. Some come twice."""
    return recording['endpoints'] + [
        c['endpoint'] for c in recording['changes'] if 'endpoint' in c]


def nodes_hidden(recording):
    """
    Whether nodes are there, but none of their names were discovered.

    Fast DDS shows a system like this if the tool doesn't share its shared memory.
    """
    endpoints = recording['endpoints']
    return bool(endpoints) and not recording['nodes'] and not any(e['node'] for e in endpoints)


def nothing_received(recording):
    """Whether no topic was heard at all, although this tool listened to at least one."""
    topics = recording['topics']
    if recording.get('probe_stopped') or any(probed['messages'] for probed in topics.values()):
        return False
    published = {e['topic'] for e in seen_endpoints(recording) if e['kind'] == 'publisher'}
    if not nodes_hidden(recording):
        # Every node publishes these, and may have nothing to say there.
        published -= ROS_TOPICS
    # What the tool couldn't listen to has a reason of its own.
    return any(topic not in topics or not topics[topic]['problem'] for topic in published)


def why_unheard(recording):
    """Return why silence on any topic proves nothing, or None if it does."""
    if recording.get('probe_stopped'):
        return f'this tool stopped listening early: {recording["probe_stopped"]}'
    return NOTHING_RECEIVED if nothing_received(recording) else None


def uses_simulated_time(recording):
    """Whether anything publishes the simulated time or reads its clock from there."""
    return any(e['topic'] == '/clock' for e in seen_endpoints(recording))
