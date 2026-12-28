#ifndef DEMO_PIPELINE__GRASP_PLANNER_HPP_
#define DEMO_PIPELINE__GRASP_PLANNER_HPP_

#include <optional>
#include <string>

#include "geometry_msgs/msg/pose_stamped.hpp"
#include "geometry_msgs/msg/transform_stamped.hpp"
#include "rclcpp/rclcpp.hpp"
#include "tf2_ros/buffer.h"
#include "tf2_ros/transform_listener.h"
#include "vision_msgs/msg/detection2_d_array.hpp"

namespace demo_pipeline
{

/// Turns each detection into a target for the arm, in the frame of the arm's base.
class GraspPlanner : public rclcpp::Node
{
public:
  explicit GraspPlanner(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());

protected:
  /// Called once per detection message. Publishes one target, or nothing if a
  /// transform it needs is missing or too old.
  virtual void on_detections(const vision_msgs::msg::Detection2DArray & detections);

private:
  /// The newest transform from the arm's base to `frame`, unless it is too old.
  std::optional<geometry_msgs::msg::TransformStamped> fresh_transform(const std::string & frame);
  void warn_if_idle();

  tf2_ros::Buffer buffer_;
  tf2_ros::TransformListener listener_;
  rclcpp::Publisher<geometry_msgs::msg::PoseStamped>::SharedPtr publisher_;
  rclcpp::Subscription<vision_msgs::msg::Detection2DArray>::SharedPtr subscription_;
  rclcpp::TimerBase::SharedPtr watchdog_;
  rclcpp::Time last_detections_;
  rclcpp::Time last_target_;
  /// Why the latest detections gave no target.
  std::string problem_;
};

}  // namespace demo_pipeline

#endif  // DEMO_PIPELINE__GRASP_PLANNER_HPP_
