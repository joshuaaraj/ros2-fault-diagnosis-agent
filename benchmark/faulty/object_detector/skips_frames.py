#!/usr/bin/env python3
"""
Uses only every third image, so that a 15 Hz camera gives 5 Hz.

It doesn't sleep instead, because old images would then queue up, and the object's frame could
become stale too.
"""
from demo_perception.object_detector import ObjectDetector
import rclpy
from rclpy.executors import ExternalShutdownException


class SkippingObjectDetector(ObjectDetector):

    _received = 0

    def on_image(self, image):
        self._received += 1
        if self._received % 3 == 0:
            super().on_image(image)


rclpy.init()
try:
    rclpy.spin(SkippingObjectDetector())
except (KeyboardInterrupt, ExternalShutdownException):
    pass
finally:
    rclpy.try_shutdown()
