"""Python probe: raw subscriptions plus message info, on one single-threaded executor.

Usage: probe.py WINDOW_S SLEEP_MS TOPIC=TYPE...   (SLEEP_MS overloads the probe on purpose)
For Image topics it also compares each sequence number with the counter the publisher put in frame_id.
"""
import json, struct, sys, time
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import QoSProfile, ReliabilityPolicy
from rclpy.serialization import deserialize_message
from rosidl_runtime_py.utilities import get_message

window, sleep_ms = float(sys.argv[1]), float(sys.argv[2])
rclpy.init()
node = rclpy.create_node('probe_py', enable_rosout=False, start_parameter_services=False)
st, on = {}, False


def make(topic, ty):
    st[topic] = []
    is_image = ty.endswith('/Image')
    # Where the first header.stamp starts in the serialised message (after the 4-byte CDR header)
    offset = {'tf2_msgs/msg/TFMessage': 8, 'std_msgs/msg/UInt32': None}.get(ty, 4)

    def cb(raw, info):
        if not on:
            return
        age = counter = None
        if offset:
            sec, ns = struct.unpack_from('<iI', raw, offset)
            age = round(time.time() - sec - ns * 1e-9, 4)
        if is_image:
            counter = int(raw[16:16 + struct.unpack_from('<I', raw, 12)[0] - 1])
        key = topic
        if offset == 8:  # /tf has several publishers and rclpy hides which one sent a message: split by child frame
            key = topic + ' ' + deserialize_message(raw, get_message(ty)).transforms[0].child_frame_id
        st.setdefault(key, []).append((info['publication_sequence_number'], info['source_timestamp'],
                          age, counter))
        if sleep_ms:
            time.sleep(sleep_ms / 1000)
    return cb


for a in sys.argv[3:]:
    t, ty = a.split('=')
    node.create_subscription(get_message(ty), t, make(t, ty),
                             QoSProfile(depth=5, reliability=ReliabilityPolicy.BEST_EFFORT), raw=True)
ex = SingleThreadedExecutor()
ex.add_node(node)


def spin(s):
    end = time.monotonic() + s
    while time.monotonic() < end:
        ex.spin_once(0.05)


spin(3)
on = True
w0, c0 = time.time_ns(), time.process_time()
spin(window)
cpu, w1 = time.process_time() - c0, time.time_ns()
out = {}
for t, r in st.items():
    if not r:
        out[t] = [{'n': 0}]
        continue
    seq = [x[0] for x in r]
    if seq[0] is None:  # Cyclone DDS: no sequence numbers, so loss can't be measured
        out[t] = [{'n': len(r), 'seq': None, 'stamp_age': r[-1][2]}]
        continue
    dt = (r[-1][1] - r[0][1]) * 1e-9
    d = {'n': len(r), 'expected': seq[-1] - seq[0] + 1, 'rate': round((seq[-1] - seq[0]) / dt, 2) if dt else 0,
         't0': r[0][1], 't1': r[-1][1], 'stamp_age': r[-1][2],
         'seq_resets': sum(b <= a for a, b in zip(seq, seq[1:]))}
    if r[0][3] is not None:
        d['seq_minus_counter'] = sorted({x[0] - x[3] for x in r})
    out[t] = [d]
print(json.dumps({'probe': 'py', 'w0': w0, 'w1': w1, 'cpu_pct': round(100 * cpu / ((w1 - w0) * 1e-9), 1), 'topics': out}))
