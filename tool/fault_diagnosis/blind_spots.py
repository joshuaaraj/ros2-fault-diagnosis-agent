"""What a recording can't show, so that what is missing from it isn't mistaken for a fault."""
from fault_diagnosis.dataflow import CLOCK_TOPIC, ROS_TOPICS

NOTHING_RECEIVED = 'no messages were received on any topic, although publishers are listed'
NAMELESS = 'the graph shows publishers and subscribers without the names of their nodes'
SIMULATED_TIME = 'the system uses simulated time, so the age of a stamp is unknown'


def seen_endpoints(recording):
    """Return every endpoint that was there at any time during the window. Some come twice."""
    return recording['endpoints'] + [
        c['endpoint'] for c in recording['changes'] if 'endpoint' in c]


def names_hidden(recording):
    """
    Whether a node that seems absent may be there, with its name undiscovered.

    Fast DDS shows a system like this if the tool doesn't share its shared memory. A few
    nodes may still be visible, such as those that run beside the tool.
    """
    return _has_nameless(recording) and (not recording['nodes'] or nothing_received(recording))


def nothing_received(recording):
    """
    Whether no topic was heard, although one is published that the tool could have heard.

    If the probe stopped, that is the reason instead.
    """
    topics = recording['topics']
    if recording.get('probe_stopped') or any(probed['messages'] for probed in topics.values()):
        return False
    published = {e['topic'] for e in seen_endpoints(recording) if e['kind'] == 'publisher'}
    if not _has_nameless(recording):
        # Every node publishes these, and may have nothing to say there.
        published -= ROS_TOPICS
    # What the tool couldn't listen to has a reason of its own.
    return any(topic not in topics or not topics[topic]['problem'] for topic in published)


def _has_nameless(recording):
    return any(e['node'] is None for e in recording['endpoints'])


def heard_until_s(recording):
    """Return for how much of the window the tool listened, in seconds from its start."""
    stopped, window_s = recording.get('probe_stopped'), recording['window_s']
    return min(max(stopped['t_s'], 0), window_s) if stopped else window_s


def why_unheard(recording):
    """Return why silence on any topic proves nothing, or None if it does."""
    if recording.get('probe_stopped'):
        return f'this tool stopped listening early: {recording["probe_stopped"]["reason"]}'
    return NOTHING_RECEIVED if nothing_received(recording) else None


def uses_simulated_time(recording):
    """Whether anything publishes the simulated time or reads its clock from there."""
    return any(e['topic'] == CLOCK_TOPIC for e in seen_endpoints(recording))
