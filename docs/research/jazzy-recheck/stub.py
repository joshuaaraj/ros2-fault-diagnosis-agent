"""Small Python test node. Usage: stub.py MODE [--ros-args ...]
talk     publish String on 'topic' at 10 Hz, log one line at start
stall    RELIABLE subscriber on 'image' that never takes a message (its process sleeps)
stall_be same, BEST_EFFORT; stall_all same as stall, KEEP_ALL
pipe     stand-ins for the demo pipeline: PoseStamped on /detections and /grasp_pose at 30 Hz, /joint_states for
         the Panda at 50 Hz, /cycle_count at 0.5 Hz (faster than the real 0.1 Hz, so a short window sees it)
tf RATE  publish /tf with one frame 'f<pid>' at RATE Hz
"""
import os, sys, time
import rclpy
from rclpy.qos import HistoryPolicy, QoSProfile, ReliabilityPolicy
rclpy.init()
mode = sys.argv[1]
n = rclpy.create_node('stub')
if mode == 'talk':
    from std_msgs.msg import String
    p = n.create_publisher(String, 'topic', 10)
    n.get_logger().warning('stub started')
    n.create_timer(0.1, lambda: p.publish(String(data='x')))
elif mode.startswith('stall'):
    from sensor_msgs.msg import Image
    r = ReliabilityPolicy.BEST_EFFORT if mode == 'stall_be' else ReliabilityPolicy.RELIABLE
    h = HistoryPolicy.KEEP_ALL if mode == 'stall_all' else HistoryPolicy.KEEP_LAST
    s = n.create_subscription(Image, 'image', print, QoSProfile(depth=10, reliability=r, history=h))
    time.sleep(1e6)
elif mode == 'tf':
    from geometry_msgs.msg import TransformStamped
    from tf2_msgs.msg import TFMessage
    p = n.create_publisher(TFMessage, '/tf', 100)

    def tick():
        t = TransformStamped()
        t.header.stamp = n.get_clock().now().to_msg()
        t.header.frame_id, t.child_frame_id = 'base', 'f%d' % os.getpid()
        p.publish(TFMessage(transforms=[t]))
    n.create_timer(1 / float(sys.argv[2]), tick)
elif mode == 'pipe':
    from geometry_msgs.msg import PoseStamped
    from sensor_msgs.msg import JointState
    from std_msgs.msg import UInt32

    def add(topic, ty, rate, **kw):
        p, m = n.create_publisher(ty, topic, 10), ty(**kw)

        def tick():
            if hasattr(m, 'header'):
                m.header.stamp = n.get_clock().now().to_msg()
            p.publish(m)
        n.create_timer(1 / rate, tick)
    add('/detections', PoseStamped, 30)
    add('/grasp_pose', PoseStamped, 30)
    add('/cycle_count', UInt32, 0.5)
    names = [f'panda_joint{i}' for i in range(1, 8)] + ['panda_finger_joint1']
    add('/joint_states', JointState, 50, name=names, position=[0.0] * 8)
rclpy.spin(n)
