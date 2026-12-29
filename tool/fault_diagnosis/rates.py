"""
How fast every topic was really published, from the messages that the probe heard.

A publisher numbers its messages, so a gap in the numbers is a message that the tool missed. But
the ROS graph may not show every publisher, and then a gap can also lie between two of them. So a
gap only counts if its messages fit the pace of the rest; otherwise they are doubtful.
Header stamps are recorded, but never used here: they say when data was made, not sent.
"""
from bisect import bisect_left
from statistics import median

from fault_diagnosis.blind_spots import seen_endpoints, why_unheard

SEVERAL = "it has several publishers, and ROS doesn't say which one sent a message"
OUT_OF_ORDER = 'the sequence numbers are out of order, as if there were several publishers'

# How many times faster than the usual pace the messages in a gap may have been sent.
PACE_TOLERANCE = 2

# How many other gaps show the pace if no two messages are consecutive. Fewer could each lie
# between two publishers, whose numbers rise by chance.
MIN_GAPS = 5

# How many messages show a publisher's own pace, and how many times its usual interval the silence
# after the last one may be. After a longer silence, it may have stopped.
MIN_STEADY = 3
END_TOLERANCE = 2


def measure_rates(recording):
    """Return the rate of every topic in the recording, by name."""
    return {name: _rate(name, probed, recording)
            for name, probed in sorted(recording['topics'].items())}


def unseen(name, recording):
    """Return the rate of a topic that isn't in the recording at all."""
    return _rate(name, {'problem': None, 'messages': []}, recording)


def publishers(recording, topic):
    """Return every publisher that a topic had at any time during the window, by gid."""
    return {e['gid']: e for e in seen_endpoints(recording)
            if (e['kind'], e['topic']) == ('publisher', topic)}


def publisher_stayed(recording, topic, node=None):
    """Whether the publishers of a topic, or a node's, were the same all through the window."""
    changed = {c['endpoint']['gid'] for c in recording['changes'] if 'endpoint' in c}
    return not any(gid in changed and node in (None, e['node'])
                   for gid, e in publishers(recording, topic).items())


def longest_silence(recording, topic):
    """Return the longest time in the window without a message on a topic, in seconds."""
    window_ns = recording['window_s'] * 10**9
    arrived = [min(max(ns - recording['window_start_ns'], 0), window_ns)
               for ns, *_ in recording['topics'].get(topic, {}).get('messages', [])]
    times = sorted([0, *arrived, window_ns])
    return max(b - a for a, b in zip(times, times[1:])) / 1e9


def steady_to_the_end(recording, topic):
    """
    Return when a topic's last message was sent, and how many were sent up to then, or None.

    It is None if the messages stop too long before the end of the window, or are too few to
    tell. This is for a single publisher that numbers its messages. The time is in seconds from
    the start of the window, and missed or doubtful messages count as sent.
    """
    sent = _sent_times(recording['topics'][topic]['messages'], recording['window_start_ns'])
    window_s = recording['window_s']
    received = [(t, number) for t, number in sent if 0 <= t < window_s]
    if len(received) < MIN_STEADY:
        return None
    # Missed messages must not make the pace look slower than it was.
    interval_s = median((next_t - t) / (next_number - number)
                        for (t, number), (next_t, next_number) in zip(received, received[1:]))
    last_s = received[-1][0]
    # Rounded, so that a silence of exactly the longest length is not a little longer.
    if round(window_s - last_s - END_TOLERANCE * interval_s, 6) > 0:
        return None
    return last_s, len(received) + sum(_missing(sent, last_s))


def is_silent(rate):
    # Doubtful messages may have been sent after all.
    return rate['rate_hz'] == 0 and not rate['doubtful']


def rate_reason(rate):
    """Say how fast a topic was published, as far as that is known."""
    topic, hz, unknown = rate['topic'], rate['rate_hz'], rate['loss_unknown_because']
    if hz is None:
        return f'the rate of {topic} is unknown: {unknown}'
    if unknown:
        return (f'{topic} was received at {hz:.2f} Hz, but how many messages this tool missed '
                f'is unknown: {unknown}')
    if is_silent(rate):
        return f'{topic} is silent'
    reason = f'{topic} is published at {hz:.2f} Hz'
    if rate['doubtful']:
        reason += ' or more'
    if rate['corrected']:
        reason += (f', corrected for the {rate["lost"]} of {rate["received"] + rate["lost"]} '
                   'messages that this tool missed')
    if rate['doubtful']:
        reason += (f', not counting {rate["doubtful"]} that its sequence numbers skip: this tool '
                   'may have missed them, or the gap lies between two publishers')
    return reason


def _rate(name, probed, recording):
    window_s = recording['window_s']
    start_ns = recording['window_start_ns']
    sent = _sent_times(probed['messages'], start_ns)
    # Without these the rate is still a lower bound: the tool can only have missed messages.
    problem = unheard = probed['problem'] or why_unheard(recording)
    if not problem and len(publishers(recording, name)) > 1:
        problem = SEVERAL
    if not problem and any(number is None for _, number in sent):
        problem = 'the messages carry no sequence numbers'
    if not problem and any(b <= a for (_, a), (_, b) in zip(sent, sent[1:])):
        problem = OUT_OF_ORDER
    if not problem:
        received = sum(0 <= t < window_s for t, _ in sent)
        return _result(name, received, *_missing(sent, window_s), window_s)
    # Several publishers can each have their own clock, so count by arrival instead.
    received = sum(0 <= arrived - start_ns < window_s * 1e9
                   for arrived, *_ in probed['messages'])
    if received:
        return _result(name, received, None, None, window_s, problem)
    if unheard:
        return {**_result(name, 0, None, None, window_s, problem), 'rate_hz': None}
    # Silence is 0 Hz, whoever should have published.
    return _result(name, 0, None, None, window_s)


def _sent_times(messages, start_ns):
    """
    Return when each message was sent, in seconds from the start of the window, and its number.

    This is for a single publisher. Its quickest message is taken to have arrived at once, which
    removes the difference between the clocks of two machines.
    """
    delay_ns = min((arrived - sent for arrived, sent, *_ in messages), default=0)
    return sorted((((sent + delay_ns - start_ns) / 1e9, number)
                   for _, sent, number, _ in messages), key=lambda pair: pair[0])


def _missing(sent, window_s):
    """
    Count the missing messages that fall into the window, spreading each gap out evenly.

    Return how many the tool lost, and how many are doubtful.
    """
    steps = [(t, next_t - t, next_number - number)
             for (t, number), (next_t, next_number) in zip(sent, sent[1:])]
    # The time from one message to the next, if the missing ones were sent evenly.
    intervals_s = sorted(length_s / gap for _, length_s, gap in steps)
    comparable = any(gap == 1 for *_, gap in steps) or len(steps) > MIN_GAPS
    lost = doubtful = 0
    for t, length_s, gap in steps:
        if gap == 1:
            continue
        missing = sum(0 <= t + length_s * i / gap < window_s for i in range(1, gap))
        interval_s = length_s / gap
        if comparable and _median_without(intervals_s, interval_s) <= PACE_TOLERANCE * interval_s:
            lost += missing
        else:
            doubtful += missing
    return lost, doubtful


def _median_without(ordered, value):
    """Return the median of a sorted list after taking out one value; the higher of two."""
    middle = (len(ordered) - 1) // 2
    return ordered[middle if middle < bisect_left(ordered, value) else middle + 1]


def _result(name, received, lost, doubtful, window_s, problem=None):
    return {
        'topic': name,
        'rate_hz': round((received + (lost or 0)) / window_s, 3),
        'received': received,
        'lost': lost,
        # Missing messages that may never have existed, so the rate leaves them out.
        'doubtful': doubtful,
        # Whether the rate was corrected for messages that the tool itself missed.
        'corrected': bool(lost),
        'loss_unknown_because': problem,
    }
