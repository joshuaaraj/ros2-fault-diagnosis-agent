"""Copy what RViz draws from the pipeline's ROS domain, 0, to RViz's own, 1."""
import rclpy
from rclpy.executors import SingleThreadedExecutor
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from tf2_msgs.msg import TFMessage

# Best effort, so that a slow RViz can't hold the pipeline back.
MOVING = QoSProfile(depth=100, reliability=ReliabilityPolicy.BEST_EFFORT)
LATCHED = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL)
TOPICS = [
    (TFMessage, '/tf', MOVING, 100),
    (TFMessage, '/tf_static', LATCHED, LATCHED),
    (String, '/robot_description', LATCHED, LATCHED),
]


def start_node(domain):
    context = rclpy.Context()
    rclpy.init(context=context, domain_id=domain)
    # `ros2 node list` leaves out names that start with an underscore.
    return rclpy.create_node('_film', context=context, enable_rosout=False,
                             start_parameter_services=False)


def main():
    pipeline, rviz = start_node(0), start_node(1)
    for type_, topic, read_qos, write_qos in TOPICS:
        publisher = rviz.create_publisher(type_, topic, write_qos)
        pipeline.create_subscription(type_, topic, publisher.publish, read_qos, raw=True)
    executor = SingleThreadedExecutor(context=pipeline.context)
    executor.add_node(pipeline)
    executor.spin()


if __name__ == '__main__':
    main()
