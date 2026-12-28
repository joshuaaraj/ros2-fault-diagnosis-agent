"""Watch the running pipeline from inside its container and print what was seen as JSON."""
import json
import sys
import time

from geometry_msgs.msg import PoseStamped
import numpy as np
import rclpy
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from sensor_msgs.msg import Image, JointState
from std_msgs.msg import UInt32
from tf2_msgs.msg import TFMessage
from vision_msgs.msg import Detection2DArray

WINDOW_S = float(sys.argv[1])
QOS = QoSProfile(
    depth=100,
    reliability=ReliabilityPolicy.BEST_EFFORT,
    durability=DurabilityPolicy.VOLATILE,
)
STATIC_QOS = QoSProfile(
    depth=100,
    reliability=ReliabilityPolicy.RELIABLE,
    durability=DurabilityPolicy.TRANSIENT_LOCAL,
)


def stamp_ns(header):
    return header.stamp.sec * 10**9 + header.stamp.nanosec


def square_box(image):
    """Edges (left, top, right, bottom) of whatever differs from the background, in pixels."""
    pixels = np.frombuffer(image.data, np.uint8).reshape(image.height, image.step)
    pixels = pixels[:, : image.width * 3].reshape(image.height, image.width, 3)
    rows, cols = np.nonzero((pixels != pixels[0, 0]).any(axis=2))
    if not len(rows):
        return None
    return [int(cols.min()), int(rows.min()), int(cols.max()) + 1, int(rows.max()) + 1]


rclpy.init()
node = rclpy.create_node('observer')
images, detections, targets, joint_states, cycle_counts = [], [], [], [], []
transforms, static_transforms = [], []


def keep(store):
    return lambda msg: store.append((time.time(), msg))


def endpoints(infos):
    return [{
        'node': info.node_namespace.rstrip('/') + '/' + info.node_name,
        'type': info.topic_type,
        'reliability': info.qos_profile.reliability.name.lower(),
        'durability': info.qos_profile.durability.name.lower(),
    } for info in infos if info.node_name != node.get_name()]


node.create_subscription(Image, '/camera/image', keep(images), QOS)
node.create_subscription(Detection2DArray, '/detections', keep(detections), QOS)
node.create_subscription(PoseStamped, '/grasp_pose', keep(targets), QOS)
node.create_subscription(JointState, '/joint_states', keep(joint_states), QOS)
node.create_subscription(UInt32, '/cycle_count', keep(cycle_counts), QOS)
node.create_subscription(TFMessage, '/tf', keep(transforms), QOS)
node.create_subscription(TFMessage, '/tf_static', keep(static_transforms), STATIC_QOS)

end = time.monotonic() + WINDOW_S
while time.monotonic() < end:
    rclpy.spin_once(node, timeout_sec=0.1)
ended = time.time()


def rate(store):
    """Messages per second from the first one until we stopped watching."""
    if len(store) < 2:
        return 0.0
    return (len(store) - 1) / (ended - store[0][0])


print(json.dumps({
    'topics': {
        topic: {
            'publishers': endpoints(node.get_publishers_info_by_topic(topic)),
            'subscribers': endpoints(node.get_subscriptions_info_by_topic(topic)),
        } for topic, _ in node.get_topic_names_and_types()
    },
    'rates': {
        '/camera/image': rate(images),
        '/detections': rate(detections),
        '/grasp_pose': rate(targets),
        '/joint_states': rate(joint_states),
    },
    'images': [{
        'stamp': stamp_ns(m.header),
        'frame': m.header.frame_id,
        'encoding': m.encoding,
        'size': [m.width, m.height],
        'box': square_box(m),
    } for _, m in images],
    'detections': [{
        'stamp': stamp_ns(m.header),
        'frame': m.header.frame_id,
        'centers': [[d.bbox.center.position.x, d.bbox.center.position.y] for d in m.detections],
    } for _, m in detections],
    'targets': [{
        'stamp': stamp_ns(m.header),
        'frame': m.header.frame_id,
        'xyz': [m.pose.position.x, m.pose.position.y, m.pose.position.z],
    } for _, m in targets],
    'joint_states': [{
        'stamp': stamp_ns(m.header),
        'positions': dict(zip(m.name, m.position)),
    } for _, m in joint_states],
    'cycle_counts': [m.data for _, m in cycle_counts],
    'cycle_times': [received for received, _ in cycle_counts],
    'static_frames': [
        [t.header.frame_id, t.child_frame_id] for _, m in static_transforms for t in m.transforms],
    'ended': ended,
    'transforms': [{
        'stamp': stamp_ns(t.header),
        'parent': t.header.frame_id,
        'child': t.child_frame_id,
        'received': received,
        'xyz': [t.transform.translation.x, t.transform.translation.y, t.transform.translation.z],
    } for received, m in transforms for t in m.transforms],
}))
