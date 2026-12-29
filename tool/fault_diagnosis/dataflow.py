"""How data flows from node to topic to node: what is downstream of what."""

# Topics that every ROS node brings with it, so a manifest doesn't need to list them, and
# sharing them doesn't link two nodes.
ROS_TOPICS = {'/rosout', '/parameter_events'}


def node(name):
    return 'node', name


def topic(name):
    return 'topic', name


def find_links(recording, manifest):
    """
    Map each node and topic to what it feeds: a node its topics, a topic its subscribers.

    The manifest says who publishes and subscribes to a topic. Where it doesn't, the graph does.
    """
    users = {}
    for e in recording['endpoints']:
        if e['node'] and e['topic'] not in ROS_TOPICS:
            users.setdefault((e['kind'], e['topic']), set()).add(e['node'])
    for name, expected in manifest['topics'].items():
        for field, kind in (('publishers', 'publisher'), ('subscribers', 'subscriber')):
            if field in expected:
                users[kind, name] = set(expected[field])
    links = {}
    for (kind, name), nodes in sorted(users.items()):
        for user in sorted(nodes):
            if kind == 'publisher':
                links.setdefault(node(user), []).append(topic(name))
            else:
                links.setdefault(topic(name), []).append(node(user))
    return links


def inputs(links, user):
    """Return the names of the topics that a node subscribes to."""
    return [name for (kind, name), fed in links.items() if kind == 'topic' and node(user) in fed]


def find_path(links, start, end):
    """Return the shortest way downstream from start to end, both included, or None."""
    paths = [[start]]
    seen = {start}
    for path in paths:
        if path[-1] == end:
            return path
        for following in links.get(path[-1], []):
            if following not in seen:
                seen.add(following)
                paths.append([*path, following])
    return None
