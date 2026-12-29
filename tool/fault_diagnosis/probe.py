"""
Listens to every topic and notes when each message came. Needs ROS.

It only keeps what a message says if it is a transform on a TF topic.

It asks for best effort delivery, which a publisher never waits for. Only a few topics whose
messages are stored for late subscribers need reliable delivery.
"""
import struct
import time

from rclpy.exceptions import InvalidTopicNameException
from rclpy.qos import DurabilityPolicy, HistoryPolicy, QoSProfile, ReliabilityPolicy
from rclpy.serialization import deserialize_message
from rosidl_runtime_py.utilities import get_message

from fault_diagnosis.dataflow import TF_TOPICS, TF_TYPE

# How often to fetch what has arrived. The middleware notes when each message arrives, so this
# doesn't affect the measured times.
FETCH_S = 0.01

# How many messages may wait while the tool is busy.
DEPTH = 50
PASSING = QoSProfile(
    history=HistoryPolicy.KEEP_LAST, depth=DEPTH,
    reliability=ReliabilityPolicy.BEST_EFFORT, durability=DurabilityPolicy.VOLATILE)
STORED = QoSProfile(
    history=HistoryPolicy.KEEP_LAST, depth=DEPTH,
    reliability=ReliabilityPolicy.RELIABLE, durability=DurabilityPolicy.TRANSIENT_LOCAL)

# Topics whose messages are sent once and stored for whoever comes later.
STORED_TOPICS = {'/tf_static', '/rosout', '/robot_description'}

NO_SEQUENCE_NUMBER = 2**64 - 1


class Probe:

    def __init__(self, node, unavailable, intended_types):
        """`unavailable` are topics that this node can't listen to, by reason."""
        self.topics = {}
        # When and why it stopped listening before it was told to, if it did: the time in
        # nanoseconds since 1970, and the reason.
        self.stopped = None
        self._node = node
        self._unavailable = unavailable
        self._intended_types = intended_types
        self._qos = {}
        self._subscriptions = {}

    def follow(self, endpoints):
        """Start listening to what is new in the graph or the manifest."""
        self._attempt(self._follow, endpoints)

    def listen(self, until):
        """Note every message until this time on the monotonic clock, and all that wait then."""
        while (left := until - time.monotonic()) > 0:
            self._attempt(self._fetch)
            time.sleep(min(FETCH_S, left))
        self._attempt(self._fetch)

    def _attempt(self, step, *arguments):
        """Do this, unless the probe has stopped. An error stops it, but not the recording."""
        if self.stopped:
            return
        try:
            step(*arguments)
        # Whatever it is, the graph can still be recorded, and what was heard so far.
        except Exception as error:
            self.stopped = time.time_ns(), f'{type(error).__name__}: {error}'

    def _follow(self, endpoints):
        users = {topic: [] for topic in self._intended_types}
        for e in sorted(endpoints, key=lambda e: e['kind'] != 'publisher'):
            users.setdefault(e['topic'], []).append(e)
        for topic, found in users.items():
            publishers = [e for e in found if e['kind'] == 'publisher']
            # What the publishers store decides how to subscribe, so wait for one.
            if topic in STORED_TOPICS and not publishers:
                continue
            if topic not in self.topics:
                types = [e['type'] for e in publishers]
                types += filter(None, [self._intended_types.get(topic)])
                types += [e['type'] for e in found]
                if types:
                    self._subscribe(topic, types[0], publishers)
            if topic in self.topics:
                self._check(topic, publishers)

    def _fetch(self):
        # Without an executor, whose overhead per message would make an overload more likely.
        for topic, (subscription, has_header) in self._subscriptions.items():
            messages = self.topics[topic]['messages']
            with subscription.handle:
                # Take no more than can be waiting, so that a flood can't hold up the rest.
                for _ in range(DEPTH):
                    taken = subscription.handle.take_message(subscription.msg_type, True)
                    if taken is None:
                        break
                    note = _note(*taken, has_header)
                    # Read both before keeping either, as an error may not leave one without
                    # the other.
                    if 'transforms' in self.topics[topic]:
                        self.topics[topic]['transforms'].append(
                            _transforms(taken[0], subscription.msg_type))
                    messages.append(note)

    def _subscribe(self, topic, type_, publishers):
        probed = {'type': type_, 'problem': self._unavailable.get(topic), 'messages': []}
        if topic in TF_TOPICS and type_ == TF_TYPE:
            probed['transforms'] = []
        self.topics[topic] = probed
        if probed['problem']:
            return
        stored = topic in STORED_TOPICS and all(map(_stores, publishers))
        self._qos[topic] = STORED if stored else PASSING
        try:
            message_type = get_message(type_)
            subscription = self._node.create_subscription(
                message_type, topic, lambda message: None, self._qos[topic], raw=True)
            self._subscriptions[topic] = subscription, _has_header(message_type)
        except (ImportError, AttributeError, ValueError) as error:
            probed['problem'] = f'its type {type_} is not installed beside this tool ({error})'
        except (RuntimeError, InvalidTopicNameException) as error:
            probed['problem'] = f'this tool could not subscribe to it ({error})'

    def _check(self, topic, publishers):
        """Say so if a publisher can't be heard with the subscription that was made."""
        probed = self.topics[topic]
        if probed['problem']:
            return
        for e in publishers:
            if e['type'] != probed['type']:
                probed['problem'] = (
                    f'it is published as {e["type"]}, but this tool listens for {probed["type"]}')
            elif self._qos[topic] is STORED and not _stores(e):
                probed['problem'] = 'a publisher appeared that does not store its messages'


def _note(message, info, has_header):
    number = info['publication_sequence_number']
    return [
        info['received_timestamp'],
        info['source_timestamp'],
        None if number == NO_SEQUENCE_NUMBER else number,
        _header_stamp(message) if has_header else None,
    ]


def _transforms(message, message_type):
    return [_transform(t) for t in deserialize_message(message, message_type).transforms]


def _transform(stamped):
    stamp, moved, turned = (
        stamped.header.stamp, stamped.transform.translation, stamped.transform.rotation)
    return [
        stamped.header.frame_id,
        stamped.child_frame_id,
        stamp.sec * 10**9 + stamp.nanosec,
        [moved.x, moved.y, moved.z],
        [turned.x, turned.y, turned.z, turned.w],
    ]


def _has_header(message_type):
    return next(iter(message_type.get_fields_and_field_types().values()), '') == 'std_msgs/Header'


def _header_stamp(message):
    """Read the stamp from a serialised message, whose first field is a header."""
    # Byte 1 gives the byte order. The fields start at byte 4.
    seconds, nanoseconds = struct.unpack_from('<iI' if message[1] & 1 else '>iI', message, 4)
    return seconds * 10**9 + nanoseconds


def _stores(endpoint):
    qos = endpoint['qos']
    return (qos['reliability'], qos['durability']) == ('reliable', 'transient_local')
