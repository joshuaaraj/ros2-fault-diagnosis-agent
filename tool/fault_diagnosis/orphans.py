"""
Topics with only one side: subscribers without a publisher, or publishers without a subscriber.

Without a manifest, they are the only trace of a dead node or a wrong remap. The recorder leaves
this tool's own endpoints out of the recording, so they never count as a side.
"""
from fault_diagnosis.dataflow import ROS_TOPICS, TF_TOPICS


def unused_topics(recording):
    """Return the publishers of each topic that nobody subscribes to, by topic."""
    return _one_sided(recording, 'publisher')


def measure_publishers(recording):
    """
    Check that each topic that a node subscribes to has a publisher.

    One that has none is only a suspected violation, since a node can have inputs that it doesn't
    need. `blamed` is the fault that this suggests to the rules.
    """
    orphans = {topic: users for topic, users in _one_sided(recording, 'subscriber').items()
               if not _comes_with_tf(topic, recording)}
    departed = {topic: _departed_publishers(topic, recording) for topic in orphans}
    unused = {topic: users for topic, users in unused_topics(recording).items()
              if topic not in TF_TOPICS}
    fitting = {topic: _fitting(users, unused) for topic, users in orphans.items()
               if topic not in TF_TOPICS and not departed[topic]}
    return [
        _measurement(topic, _names(users), orphans, departed, fitting, unused, recording)
        for topic, users in sorted(_by_topic(recording, 'subscriber').items())]


def _measurement(topic, subscribers, orphans, departed, fitting, unused, recording):
    found = {'blamed': None, 'fits': [], 'doubt': None, 'settled_by': []}
    reason = f'{topic} has a publisher'
    if topic in orphans:
        reason = f'nobody publishes {topic}, to which {name_nodes(subscribers, "subscribes")}'
        if departed[topic]:
            found |= _blame_departed(topic, departed[topic], recording)
            reason += f'; {name_nodes(departed[topic])} did, until it stopped during the window'
        elif fitting.get(topic):
            rivals = [t for t, fits in fitting.items() if set(fits) & set(fitting[topic])]
            found |= _blame_remap(topic, subscribers, fitting[topic], unused, rivals)
            reason += '; ' + ' and '.join(
                f'{name_nodes(_names(unused[t]), "publishes")} {t} of the same type, '
                'to which nobody subscribes' for t in fitting[topic])
        else:
            found |= _blame(None, topic, ['nodes', f'topics.{topic}.publishers'])
    failed = topic in orphans
    return {
        'check': 'topic_published',
        'node': None,
        'topic': topic,
        'status': 'failed' if failed else 'passed',
        'problem': None,
        'value': 'no publisher' if failed else 'published',
        'limit': 'a publisher',
        'manifest_entry': None,
        'reason': reason,
        'subscribers': subscribers,
        # The fault that this suggests. Its location is null if the node's name is unknown.
        'blamed': found['blamed'],
        # The topics that may be the other end of a wrong remap.
        'fits': found['fits'],
        # Why nobody is blamed.
        'doubt': found['doubt'],
        'settled_by': found['settled_by'],
        'label': 'suspected' if failed else None,
        'proves': None,
    }


def _blame(location, topic, settled_by, fault_type='dead_node', others=()):
    return {'blamed': {'fault_type': fault_type, 'location': location, 'topic': topic,
                       # Who has the wrong name instead, if the blamed node doesn't.
                       'others': [name_nodes([node]) for node in others]},
            'settled_by': settled_by}


def _blame_departed(topic, departed, recording):
    entries = ['nodes', f'topics.{topic}.publishers']
    still_running = [node for node in departed if node in recording['nodes']]
    if still_running:
        return {'settled_by': entries[1:], 'doubt': (
            f'{name_nodes(still_running)} stopped publishing it during the window, but '
            f'{"is" if len(still_running) == 1 else "are"} still running')}
    if len(departed) > 1 or departed == [None]:
        return _blame(None, topic, entries)
    return _blame(departed[0], None, ['nodes'])


def _blame_remap(topic, subscribers, fits, unused, rivals):
    """
    Suspect the node that is alone on its side, and the subscriber if both are.

    It is the subscriber that visibly lacks something: nobody may need the other topic.
    """
    settled_by = [f'topics.{t}.subscribers' for t in fits]
    publishers = _names(unused[fits[0]]) if len(fits) == 1 else []
    found = {'fits': fits, 'settled_by': settled_by}
    if len(fits) < len(rivals):
        return {**found, 'doubt': f'{name_nodes(rivals)} each lack a publisher, and only '
                                  f'{name_nodes(fits)} could be a wrong name for one of them'}
    if len(subscribers) == 1 and subscribers[0]:
        blamed = _blame(subscribers[0], fits[0] if len(fits) == 1 else None, settled_by,
                        'wrong_remap', _names([e for t in fits for e in unused[t]]))
    elif len(publishers) == 1 and publishers[0]:
        blamed = _blame(publishers[0], topic, [f'topics.{topic}.publishers'], 'wrong_remap',
                        subscribers)
    else:
        return {**found, 'doubt': (
            f'nothing shows whether {topic} or {name_nodes(fits)} is the wrong name, or whose')}
    return {**found, **blamed}


def _fitting(subscribers, unused):
    """Return the unused topics that may be the one that these subscribers want."""
    types, nodes = {e['type'] for e in subscribers}, {e['node'] for e in subscribers}
    # A node that lacks its input and whose output nobody uses is not wired to itself.
    return sorted(
        topic for topic, publishers in unused.items()
        if types & {e['type'] for e in publishers} and {e['node'] for e in publishers} - nodes)


def _comes_with_tf(topic, recording):
    """
    Whether a TF listener would subscribe to this topic even if only the other is used.

    If nobody publishes either, that is only counted once, for /tf.
    """
    used = {(e['kind'], e['topic']) for e in recording['endpoints'] if e['topic'] in TF_TOPICS}
    return topic in TF_TOPICS and (
        any(kind == 'publisher' for kind, _ in used)
        or topic == '/tf_static' and ('subscriber', '/tf') in used)


def _departed_publishers(topic, recording):
    """Return the nodes that published a topic at some time in the window. None is undiscovered."""
    return _names([c['endpoint'] for c in recording['changes'] if 'endpoint' in c
                   and (c['endpoint']['kind'], c['endpoint']['topic']) == ('publisher', topic)])


def _one_sided(recording, kind):
    other = _by_topic(recording, 'subscriber' if kind == 'publisher' else 'publisher')
    return {topic: users for topic, users in _by_topic(recording, kind).items()
            if topic not in other}


def _by_topic(recording, kind):
    found = {}
    for e in recording['endpoints']:
        if e['kind'] == kind and e['topic'] not in ROS_TOPICS:
            found.setdefault(e['topic'], []).append(e)
    return dict(sorted(found.items()))


def _names(endpoints):
    return sorted({e['node'] for e in endpoints}, key=lambda name: name or '')


def name_nodes(names, verb=''):
    """Join names, with a verb given in its singular form."""
    joined = ' and '.join(name or 'an undiscovered node' for name in names)
    return f'{joined} {verb if len(names) == 1 else verb[:-1]}'.strip()
