#!/usr/bin/env python3
"""A harmless node that the manifest doesn't list. Publishes the brightness of each image."""
import numpy as np
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import qos_profile_sensor_data
from sensor_msgs.msg import Image
from std_msgs.msg import Float32


class ImageMonitor(Node):

    def __init__(self):
        super().__init__('image_monitor')
        self._stats = self.create_publisher(Float32, '/image_stats', 10)
        self._images = self.create_subscription(
            Image, '/camera/image', self.on_image, qos_profile_sensor_data)

    def on_image(self, image):
        brightness = np.frombuffer(image.data, np.uint8).mean()
        self._stats.publish(Float32(data=float(brightness)))


rclpy.init()
try:
    rclpy.spin(ImageMonitor())
except (KeyboardInterrupt, ExternalShutdownException):
    pass
