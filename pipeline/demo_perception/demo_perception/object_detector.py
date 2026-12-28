"""Finds a coloured square in camera images and publishes where it is."""
from typing import NamedTuple

from geometry_msgs.msg import TransformStamped
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSPolicyKind, QoSProfile, ReliabilityPolicy
from rclpy.qos_overriding_options import QoSOverridingOptions
from sensor_msgs.msg import Image
from tf2_ros import TransformBroadcaster
from vision_msgs.msg import Detection2D, Detection2DArray, ObjectHypothesisWithPose

# Ideal pinhole camera looking straight down, as drawn by /camera_driver.
FOCAL_LENGTH_PX = 277.0
IMAGE_CENTRE_PX = (160.0, 120.0)
TABLE_DISTANCE_M = 1.0

# How much redder than green and blue a pixel must be to belong to the square.
MIN_REDNESS = 80

# How long to go without an image before saying so. Longer than start-up takes.
IMAGE_TIMEOUT_S = 5.0


class Square(NamedTuple):
    """The square's edges in an image, in pixels."""

    left: int
    top: int
    right: int
    bottom: int

    @property
    def centre(self):
        return (self.left + self.right) / 2, (self.top + self.bottom) / 2


def qos_overrides():
    """
    Policies that `qos_overrides` parameters may change on our topics.

    `with_default_policies()` leaves out durability, and rclpy then ignores a
    durability override without an error.
    """
    return QoSOverridingOptions(policy_kinds=[
        QoSPolicyKind.HISTORY,
        QoSPolicyKind.DEPTH,
        QoSPolicyKind.RELIABILITY,
        QoSPolicyKind.DURABILITY,
    ])


def find_square(image):
    """Return the Square in an image, or None."""
    rows = np.frombuffer(image.data, np.uint8).reshape(image.height, image.step)
    pixels = rows[:, :image.width * 3].reshape(image.height, image.width, 3).astype(np.int16)
    redness = pixels[:, :, 0] - pixels[:, :, 1:].max(axis=2)
    ys, xs = np.nonzero(redness >= MIN_REDNESS)
    if xs.size == 0:
        return None
    return Square(int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1)


class ObjectDetector(Node):

    def __init__(self):
        super().__init__('object_detector')
        self._detections = self.create_publisher(
            Detection2DArray, '/detections',
            QoSProfile(
                depth=10,
                reliability=ReliabilityPolicy.RELIABLE,
                durability=DurabilityPolicy.VOLATILE),
            qos_overriding_options=qos_overrides())
        self._transforms = TransformBroadcaster(self)
        self._images = self.create_subscription(
            Image, '/camera/image', self.on_image,
            QoSProfile(
                depth=5,
                reliability=ReliabilityPolicy.BEST_EFFORT,
                durability=DurabilityPolicy.VOLATILE),
            qos_overriding_options=qos_overrides())
        self._last_image_time = self.get_clock().now()
        self._watchdog = self.create_timer(1.0, self._warn_if_no_images)

    def _warn_if_no_images(self):
        waited = (self.get_clock().now() - self._last_image_time).nanoseconds / 1e9
        if waited > IMAGE_TIMEOUT_S:
            self.get_logger().warning(
                f'No image received for {waited:.1f} s', throttle_duration_sec=5.0)

    def on_image(self, image):
        """Publish one detection array per image, and the object's frame if it is seen."""
        self._last_image_time = self.get_clock().now()
        square = find_square(image)
        self.publish_detections(image.header, square)
        if square is None:
            self.get_logger().warning('No object found in image', throttle_duration_sec=5.0)
            return
        self.publish_transform(image.header, square)

    def publish_detections(self, header, square):
        message = Detection2DArray(header=header)
        if square is not None:
            detection = Detection2D(header=header)
            position = detection.bbox.center.position
            position.x, position.y = square.centre
            detection.bbox.size_x = float(square.right - square.left)
            detection.bbox.size_y = float(square.bottom - square.top)
            result = ObjectHypothesisWithPose()
            result.hypothesis.class_id = 'object'
            result.hypothesis.score = 1.0
            detection.results.append(result)
            message.detections.append(detection)
        self._detections.publish(message)

    def publish_transform(self, header, square):
        x, y = square.centre
        metres_per_pixel = TABLE_DISTANCE_M / FOCAL_LENGTH_PX
        transform = TransformStamped(header=header, child_frame_id='object')
        transform.transform.translation.x = (x - IMAGE_CENTRE_PX[0]) * metres_per_pixel
        transform.transform.translation.y = (y - IMAGE_CENTRE_PX[1]) * metres_per_pixel
        transform.transform.translation.z = TABLE_DISTANCE_M
        transform.transform.rotation.w = 1.0
        self._transforms.sendTransform(transform)


def main():
    rclpy.init()
    try:
        rclpy.spin(ObjectDetector())
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        rclpy.try_shutdown()
