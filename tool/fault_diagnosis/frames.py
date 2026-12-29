"""
How old each listed frame was during the window, and which parents it had, from the transforms
that the probe heard.

A frame's age is the time since the stamp of its newest transform. The tool may have missed newer
ones, which the publisher's sequence numbers show. ROS doesn't say which publisher sent a message,
so they are followed for each child frame on its own.
"""
import math
from statistics import median

from fault_diagnosis.blind_spots import heard_until_s
from fault_diagnosis.dataflow import TF_TOPICS
from fault_diagnosis.rates import publishers

# For how much of the window a frame may be too old. A shorter hiccup is no fault.
ALLOWED_SHARE = 0.1


def heard_frames(recording):
    """Return every child frame of which a transform was received, with its topics."""
    found = {}
    for topic in TF_TOPICS:
        for _, held in _messages(recording, topic):
            for child in held:
                found.setdefault(child, set()).add(topic)
    return found


def received_parents(recording):
    """Return every parent under which each child frame was received, on either TF topic."""
    found = {}
    for topic in TF_TOPICS:
        for held in recording['topics'].get(topic, {}).get('transforms', []):
            for parent, child, *_ in held:
                # TF ignores a leading slash.
                found.setdefault(child.lstrip('/'), set()).add(parent.lstrip('/'))
    return {child: sorted(parents) for child, parents in found.items()}


def recently_heard(recording):
    """Return every child frame that was sent on /tf and arrived during the window."""
    start_ns = recording['window_start_ns']
    end_ns = start_ns + recording['window_s'] * 1e9
    return {child for (arrived, *_), held in _messages(recording, '/tf')
            if start_ns <= arrived < end_ns for child in held}


def stamp_ages_s(child, recording):
    """Return how old each stamp of a frame was when sent. One in the future is below zero."""
    return [(sent - held[child]) / 1e9 for topic in TF_TOPICS
            for (_, sent, *_), held in _messages(recording, topic) if child in held]


def usual_stamp_gap_s(child, recording):
    """
    Return how far the stamps of a frame that arrived were from when they were sent.

    It is the median, so that a few bad stamps don't count.
    """
    return median(abs(age_s) for age_s in stamp_ages_s(child, recording))


def update_intervals_s(child, topic, recording):
    """Return the time between each two transforms of a frame that came in the window."""
    start_ns = recording['window_start_ns']
    end_ns = start_ns + recording['window_s'] * 1e9
    arrived = sorted(message[0] for message, held in _messages(recording, topic)
                     if child in held and start_ns <= message[0] < end_ns)
    return [(b - a) / 1e9 for a, b in zip(arrived, arrived[1:])]


def measure_age(child, max_age_s, recording, owners):
    """
    Return how old a frame became, and the shares of the window for which it was too old.

    `owners` maps each frame to the node that is meant to publish it, if that is known.
    """
    topic = '/tf' if '/tf' in heard_frames(recording).get(child, {'/tf'}) else '/tf_static'
    messages = _messages(recording, topic)
    # What shares the frame's publisher also shares its sequence numbers.
    if len(publishers(recording, topic)) == 1:
        siblings = {c for _, held in messages for c in held}
    else:
        siblings = {child} | {c for c, node in owners.items() if node == owners.get(child)}
    heard = _follow(child, messages, recording['window_start_ns'], siblings)
    window_s, until_s = recording['window_s'], heard_until_s(recording)
    result = _too_old(heard, max_age_s, window_s, until_s)
    # Whether it would have been fresh enough if its stamps said when it was sent.
    since_sent = _too_old([(t, t, missed) for t, _, missed in heard], max_age_s, window_s, until_s)
    result['old_when_sent'] = bool(heard) and (
        result['over_limit_share'] > ALLOWED_SHARE >= since_sent['over_limit_share'])
    return result


def _messages(recording, topic):
    """Return each message on a TF topic, with the stamps of the frames in it."""
    probed = recording['topics'].get(topic, {})
    # TF ignores a leading slash.
    return [(message, {child.lstrip('/'): stamp_ns for _, child, stamp_ns, *_ in held})
            for message, held in zip(probed.get('messages', []), probed.get('transforms', []))]


def _follow(child, messages, start_ns, siblings):
    """
    Return when each transform of a frame came, its stamp, and how many were missed after it.

    Times are in seconds from the start of the window. As with rates, the quickest message is
    taken to have arrived at once, which removes the difference between two machines' clocks.
    """
    delay_ns = min((arrived - sent for (arrived, sent, *_), held in messages if child in held),
                   default=0)
    followed = []
    others = set()
    last = None
    for (_, sent, number, _), held in sorted(messages, key=lambda row: row[0][1]):
        if child not in held:
            if siblings.issuperset(held):
                others.add(number)
            continue
        if followed:
            followed[-1][2] = _missed(last, number, others)
        followed.append([(sent + delay_ns - start_ns) / 1e9,
                         (held[child] + delay_ns - start_ns) / 1e9, 0])
        last, others = number, set()
    return followed


def _missed(number, next_number, others):
    """Return how many messages may be missing between two, or infinity if nobody knows."""
    if number is None or next_number is None:
        return math.inf
    if next_number <= number:
        # The publisher was replaced by one that counts from 1.
        number = 0
    return next_number - number - 1 - sum(
        n is not None and number < n < next_number for n in others)


def _too_old(heard, max_age_s, window_s, until_s):
    """
    Add up for how long a frame was certainly too old, and for how long it only may have been.

    Each missed message may have kept the frame fresh for its maximum age, but no longer.
    The tool listened until `until_s`, and nobody knows how old the frame was after that.
    """
    # Before the first transform, one that came just before the window may still have been fresh.
    first_s = min(heard[0][0], until_s) if heard else until_s
    head_s = max(0, first_s)
    unseen_s = min(head_s, max_age_s)
    over_s, worst_s, missed_s, missed_count = head_s - unseen_s, head_s, 0, 0
    newest_s = -math.inf
    ends = [t for t, *_ in heard[1:]] + [until_s]
    for (came_s, stamp_s, missed), end_s in zip(heard, ends):
        newest_s = max(newest_s, stamp_s)
        start_s, end_s = max(came_s, 0), min(end_s, until_s)
        if end_s <= start_s:
            continue
        too_old_s = max(0, end_s - max(start_s, newest_s + max_age_s))
        doubtful_s = min(too_old_s, missed * max_age_s)
        over_s += too_old_s - doubtful_s
        missed_s += doubtful_s
        missed_count += missed
        # However the missed messages were spread, one wait was at least this long.
        worst_s = max(worst_s, (end_s - newest_s) / (missed + 1))
        if came_s >= 0:
            worst_s = max(worst_s, came_s - newest_s)
    return {
        'worst_age_s': round(worst_s, 3),
        'over_limit_share': round(over_s / window_s, 4),
        # Time that is not counted, as it may be the tool that missed the newer transforms,
        'missed_share': round(missed_s / window_s, 4),
        # or as the last transform may have come just before the tool began to listen, or a new
        # one after it stopped.
        'unseen_share': round((unseen_s + window_s - until_s) / window_s, 4),
        'missed': None if missed_count == math.inf else missed_count,
    }


def describe(measurements):
    """
    Return the texts for one frame's measurement, or for several alike from one publisher.

    They use nothing but the measurements, so that the printed report can share a line.
    """
    first = measurements[0]
    names = ', '.join(m['frame'] for m in measurements)
    was = 'was' if len(measurements) == 1 else 'were'
    limit = first['max_age_s']
    if first['problem']:
        reason, value = f'{names}: {first["problem"]}', 'unknown'
    elif not first['arrived']:
        reason, value = f'{names} never arrived', 'never arrived'
    elif limit is None:
        reason, value = f'{names} arrived', 'arrived'
    else:
        worst_s = max(m['worst_age_s'] for m in measurements)
        value = f'{worst_s:.2f} s old at worst, too old for {_share(measurements)} of the window'
        reason = (f'{names} {was} older than {limit:g} s for {_share(measurements)} of the window, '
                  f'and {worst_s:.2f} s old at worst')
        if not any(m['over_limit_share'] for m in measurements):
            reason = f'{names} {was} never known to be older than {limit:g} s'
    if first['old_when_sent'] and not first['problem']:
        reason += ', being old already when sent'
    if first['status'] == 'failed' and first['responding'] is False:
        reason += f', and {first["node"]} does not answer parameter calls'
    text = ('arrives' if limit is None else
            f'at most {limit:g} s old for {1 - ALLOWED_SHARE:.0%} of the window')
    if first['default_limit']:
        missing = 'max_age_s' if first['node'] else 'max_age_s, publisher'
        return {'value': value, 'limit': f"{text}, which is this tool's default",
                'manifest_entry': None, 'settled_by': [f'frames: {names} ({missing})'],
                'reason': reason}
    kind = 'static' if first['static'] else f'max_age_s: {limit:g}' if limit else 'listed'
    return {
        'value': value,
        'limit': text,
        'manifest_entry': f'frames: {names} ({kind})',
        'settled_by': [],
        'reason': reason,
    }


def alike(measurement):
    """Return what frames must have in common to be described together."""
    return tuple(measurement[field] for field in (
        'check', 'node', 'topic', 'status', 'label', 'static', 'max_age_s', 'arrived',
        'default_limit', 'old_when_sent', 'responding', 'problem'))


def _share(measurements):
    shares = [m['over_limit_share'] for m in measurements]
    low, high = f'{min(shares):.0%}', f'{max(shares):.0%}'
    doubtful = any(m['missed_share'] or m['unseen_share'] for m in measurements)
    return ('at least ' if doubtful else '') + (low if low == high else f'{low} to {high}')
