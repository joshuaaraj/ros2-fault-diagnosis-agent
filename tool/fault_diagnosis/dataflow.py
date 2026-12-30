"""How data flows from node to topic or frame to node: what is downstream of what."""

# Topics that every ROS node brings with it, so a manifest doesn't need to list them, and
# sharing them doesn't link two nodes.
LOG_TOPIC = '/rosout'
ROS_TOPICS = {LOG_TOPIC, '/parameter_events'}

# The topics that carry frames.
TF_TOPICS = ('/tf', '/tf_static')
TF_TYPE = 'tf2_msgs/msg/TFMessage'

# Where simulated time comes from.
CLOCK_TOPIC = '/clock'


def node(name):
    return 'node', name


def topic(name):
    return 'topic', name


def frame(child):
    return 'frame', child


def publication(user, name):
    """What one node publishes on a TF topic, which it may share with others."""
    return 'publication', (user, name)


def frame_topic(expected):
    """Return the topic that a frame in the manifest belongs on."""
    return '/tf_static' if expected.get('static') else '/tf'


def find_links(recording, manifest):
    """
    Map each node and topic to what it feeds: a node its topics, a topic its subscribers.

    The links are the intended ones in the manifest, and any others in the live graph. A node
    feeds a TF topic through the frames that the manifest says it publishes, if there are any.
    """
    users = {}
    for e in recording['endpoints']:
        if e['node'] and e['topic'] not in ROS_TOPICS:
            users.setdefault((e['kind'], e['topic']), set()).add(e['node'])
    for name, expected in manifest['topics'].items():
        for field, kind in (('publishers', 'publisher'), ('subscribers', 'subscriber')):
            users.setdefault((kind, name), set()).update(expected.get(field, []))
    links = _frame_links(manifest, users)
    for (kind, name), nodes in sorted(users.items()):
        for user in sorted(nodes):
            if kind == 'publisher' and name in TF_TOPICS:
                links.setdefault(node(user), []).append(publication(user, name))
                links.setdefault(publication(user, name), [topic(name)])
            elif kind == 'publisher':
                links.setdefault(node(user), []).append(topic(name))
            else:
                links.setdefault(topic(name), []).append(node(user))
    return links


def _frame_links(manifest, users):
    """Link each publication to its frames and those to their topic; add publishers to `users`."""
    links = {}
    for expected in manifest['frames']:
        if 'child' not in expected:
            continue
        name = frame_topic(expected)
        publishers = users.setdefault(('publisher', name), set())
        if 'publisher' in expected:
            publishers.add(expected['publisher'])
        # Without a publisher in the manifest, it could be any of them.
        for user in [expected['publisher']] if 'publisher' in expected else sorted(publishers):
            links.setdefault(publication(user, name), []).append(frame(expected['child']))
        links[frame(expected['child'])] = [topic(name)]
    return links


def inputs(links, user):
    """Return the names of the topics that a node subscribes to."""
    return [name for (kind, name), fed in links.items() if kind == 'topic' and node(user) in fed]


def find_path(links, start, end, healthy=frozenset()):
    """
    Return the shortest way downstream from start to end, both included, or None.

    No fault gets past a healthy topic or frame, so the way can't lead through one.
    """
    paths = [[start]]
    seen = {start}
    for path in paths:
        if path[-1] == end:
            return path
        for following in links.get(path[-1], []):
            if following not in seen and following not in healthy:
                seen.add(following)
                paths.append([*path, following])
    return None
