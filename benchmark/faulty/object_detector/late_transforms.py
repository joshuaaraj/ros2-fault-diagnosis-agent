#!/usr/bin/env python3
"""Stamps the object's transform 2 s late, but not its detections."""
from copy import deepcopy

from demo_perception.object_detector import ObjectDetector
import rclpy
from rclpy.executors import ExternalShutdownException


class LateObjectDetector(ObjectDetector):

    def publish_transform(self, header, square):
        late = deepcopy(header)
        late.stamp.sec -= 2
        super().publish_transform(late, square)


rclpy.init()
try:
    rclpy.spin(LateObjectDetector())
except (KeyboardInterrupt, ExternalShutdownException):
    pass
finally:
    rclpy.try_shutdown()
