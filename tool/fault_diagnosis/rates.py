"""
How fast every topic was really published, from the messages that the probe heard.

A publisher numbers its messages, so a gap in the numbers is a message that the tool missed.
Header stamps are recorded, but never used here: they say when data was made, not sent.
"""

SEVERAL = "it has several publishers, and ROS doesn't say which one sent a message"
OUT_OF_ORDER = 'the sequence numbers are out of order, as if there were several publishers'


def measure_rates(recording):
    """Return the rate of every topic in the recording, by name."""
    return {name: _rate(name, probed, recording)
            for name, probed in sorted(recording['topics'].items())}


def silent(name):
    """Return the rate of a topic that was never seen at all."""
    return _result(name, 0, 0, 1.0)


def publishers(recording, topic):
    """Return the gids of every publisher that a topic had at any time during the window."""
    changed = [c['endpoint'] for c in recording['changes'] if 'endpoint' in c]
    return {e['gid'] for e in recording['endpoints'] + changed
            if (e['kind'], e['topic']) == ('publisher', topic)}


def _rate(name, probed, recording):
    window_s = recording['window_s']
    start_ns = recording['window_start_ns']
    sent = _sent_times(probed['messages'], start_ns)
    # Without these the rate is still a lower bound: the tool can only have missed messages.
    problem = probed['problem']
    if not problem and len(publishers(recording, name)) > 1:
        problem = SEVERAL
    if not problem and any(number is None for _, number in sent):
        problem = 'the messages carry no sequence numbers'
    if not problem and any(b <= a for (_, a), (_, b) in zip(sent, sent[1:])):
        problem = OUT_OF_ORDER
    if not problem:
        received = sum(0 <= t < window_s for t, _ in sent)
        return _result(name, received, _lost(sent, window_s), window_s)
    # Several publishers can each have their own clock, so count by arrival instead.
    received = sum(0 <= arrived - start_ns < window_s * 1e9
                   for arrived, *_ in probed['messages'])
    if received:
        return _result(name, received, None, window_s, problem)
    if probed['problem']:
        return {**_result(name, 0, None, window_s, problem), 'rate_hz': None}
    # Silence is 0 Hz, whoever should have published.
    return _result(name, 0, None, window_s)


def _sent_times(messages, start_ns):
    """
    Return when each message was sent, in seconds from the start of the window, and its number.

    This is for a single publisher. Its quickest message is taken to have arrived at once, which
    removes the difference between the clocks of two machines.
    """
    delay_ns = min((arrived - sent for arrived, sent, *_ in messages), default=0)
    return sorted((((sent + delay_ns - start_ns) / 1e9, number)
                   for _, sent, number, _ in messages), key=lambda pair: pair[0])


def _lost(sent, window_s):
    """Count the missing messages that fall into the window, spreading each gap out evenly."""
    lost = 0
    for (t, number), (next_t, next_number) in zip(sent, sent[1:]):
        gap = next_number - number
        lost += sum(0 <= t + (next_t - t) * i / gap < window_s for i in range(1, gap))
    return lost


def _result(name, received, lost, window_s, problem=None):
    return {
        'topic': name,
        'rate_hz': round((received + (lost or 0)) / window_s, 3),
        'received': received,
        'lost': lost,
        # Whether the rate was corrected for messages that the tool itself missed.
        'corrected': bool(lost),
        'loss_unknown_because': problem,
    }
