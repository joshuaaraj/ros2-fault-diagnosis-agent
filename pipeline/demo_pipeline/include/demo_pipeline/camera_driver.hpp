#ifndef DEMO_PIPELINE__CAMERA_DRIVER_HPP_
#define DEMO_PIPELINE__CAMERA_DRIVER_HPP_

#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/image.hpp"

namespace demo_pipeline
{

/// Publishes images of a coloured square that jumps between places on a table.
class CameraDriver : public rclcpp::Node
{
public:
  explicit CameraDriver(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());

protected:
  /// Called once per frame. Draws and publishes one image.
  virtual void capture();

  /// The time written into the next image's header.
  virtual rclcpp::Time image_stamp();

private:
  rclcpp::Publisher<sensor_msgs::msg::Image>::SharedPtr publisher_;
  rclcpp::TimerBase::SharedPtr timer_;
};

}  // namespace demo_pipeline

#endif  // DEMO_PIPELINE__CAMERA_DRIVER_HPP_
