#ifndef DEMO_PIPELINE__ARM_CONTROLLER_HPP_
#define DEMO_PIPELINE__ARM_CONTROLLER_HPP_

#include <array>
#include <chrono>
#include <cstddef>
#include <cstdint>
#include <optional>

#include "geometry_msgs/msg/pose_stamped.hpp"
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/joint_state.hpp"
#include "std_msgs/msg/u_int32.hpp"

namespace demo_pipeline
{

/// Loops an imaginary Panda arm through fixed pick-and-place poses, turning its
/// base towards the latest target. Without a target it holds its home pose.
class ArmController : public rclcpp::Node
{
public:
  /// The seven arm joints, then the finger joint that the other finger mimics.
  using Joints = std::array<double, 8>;

  explicit ArmController(const rclcpp::NodeOptions & options = rclcpp::NodeOptions());

protected:
  /// Called `publish_rate` times per second. Moves the arm and publishes its joints.
  virtual void update();

  /// The time written into the next joint state's header.
  virtual rclcpp::Time joint_state_stamp();

private:
  using Clock = std::chrono::steady_clock;

  void advance();
  void start_step(std::size_t step);
  bool has_valid_target() const;
  void publish_joint_states();

  rclcpp::Publisher<sensor_msgs::msg::JointState>::SharedPtr joint_states_;
  rclcpp::Publisher<std_msgs::msg::UInt32>::SharedPtr cycle_count_;
  rclcpp::Subscription<geometry_msgs::msg::PoseStamped>::SharedPtr targets_;
  rclcpp::TimerBase::SharedPtr timer_;

  double target_bearing_{0.0};
  std::optional<Clock::time_point> target_received_;

  /// The step being carried out, or nothing while holding the home pose.
  std::optional<std::size_t> step_;
  Clock::time_point step_started_;
  Joints from_;
  Joints to_;
  Joints joints_;
  std::uint32_t cycles_{0};
};

}  // namespace demo_pipeline

#endif  // DEMO_PIPELINE__ARM_CONTROLLER_HPP_
