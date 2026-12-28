#include "demo_pipeline/arm_controller.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

#include "demo_pipeline/qos_overrides.hpp"

namespace demo_pipeline
{
namespace
{

// A target older than this no longer starts a cycle or turns the arm.
constexpr std::chrono::duration<double> kTargetTimeout{1.0};

constexpr std::array<const char *, 8> kJointNames{
  "panda_joint1", "panda_joint2", "panda_joint3", "panda_joint4",
  "panda_joint5", "panda_joint6", "panda_joint7", "panda_finger_joint1"};

constexpr std::size_t kBaseJoint = 0;
constexpr double kOpen = 0.04;
constexpr double kClosed = 0.02;
constexpr double kPlaceBearing = -1.2;

// The hand points straight down in every pose.
constexpr ArmController::Joints kHome{0.0, -0.785, 0.0, -2.356, 0.0, 1.571, 0.785, kOpen};

enum class Base { kFixed, kTowardsTarget, kStay };

struct Step
{
  double seconds;
  Base base;  // Whether joints[kBaseJoint] is used, or replaced by a bearing.
  ArmController::Joints joints;
};

// One cycle, 10 s in total. It starts and ends at the home pose.
constexpr std::array<Step, 8> kCycle{{
  {1.75, Base::kTowardsTarget, {0.0, 0.0, 0.0, -2.2, 0.0, 2.2, 0.785, kOpen}},      // above
  {1.25, Base::kTowardsTarget, {0.0, 0.5, 0.0, -2.2, 0.0, 2.7, 0.785, kOpen}},      // down
  {0.5, Base::kStay, {0.0, 0.5, 0.0, -2.2, 0.0, 2.7, 0.785, kClosed}},              // grasp
  {1.25, Base::kStay, {0.0, 0.0, 0.0, -2.2, 0.0, 2.2, 0.785, kClosed}},             // lift
  {1.75, Base::kFixed, {kPlaceBearing, 0.0, 0.0, -2.2, 0.0, 2.2, 0.785, kClosed}},  // carry
  {1.0, Base::kFixed, {kPlaceBearing, 0.4, 0.0, -2.2, 0.0, 2.6, 0.785, kClosed}},   // lower
  {0.5, Base::kFixed, {kPlaceBearing, 0.4, 0.0, -2.2, 0.0, 2.6, 0.785, kOpen}},     // release
  {2.0, Base::kFixed, kHome},
}};

}  // namespace

ArmController::ArmController(const rclcpp::NodeOptions & options)
: rclcpp::Node("arm_controller", options), from_(kHome), to_(kHome), joints_(kHome)
{
  rcl_interfaces::msg::ParameterDescriptor descriptor;
  descriptor.description = "Joint states published per second";
  descriptor.read_only = true;
  const double publish_rate = declare_parameter("publish_rate", 50.0, descriptor);
  if (!(publish_rate > 0.0)) {
    throw std::invalid_argument("publish_rate must be greater than 0");
  }

  const auto qos = rclcpp::QoS(10).reliable().durability_volatile();
  rclcpp::PublisherOptions publisher_options;
  publisher_options.qos_overriding_options = qos_overrides();
  joint_states_ =
    create_publisher<sensor_msgs::msg::JointState>("/joint_states", qos, publisher_options);
  cycle_count_ = create_publisher<std_msgs::msg::UInt32>("/cycle_count", qos, publisher_options);

  rclcpp::SubscriptionOptions subscription_options;
  subscription_options.qos_overriding_options = qos_overrides();
  targets_ = create_subscription<geometry_msgs::msg::PoseStamped>(
    "/grasp_pose", qos,
    [this](const geometry_msgs::msg::PoseStamped & target) {
      target_bearing_ = std::atan2(target.pose.position.y, target.pose.position.x);
      target_received_ = Clock::now();
    },
    subscription_options);

  timer_ = create_wall_timer(
    std::chrono::duration<double>(1.0 / publish_rate), [this]() {update();});
  RCLCPP_INFO(get_logger(), "Holding the home pose until a target arrives");
}

rclcpp::Time ArmController::joint_state_stamp()
{
  return now();
}

void ArmController::update()
{
  advance();
  publish_joint_states();
}

void ArmController::advance()
{
  if (!step_) {
    if (has_valid_target()) {
      RCLCPP_INFO(get_logger(), "Target received, starting to pick and place");
      start_step(0);
    }
    return;
  }

  const std::chrono::duration<double> elapsed = Clock::now() - step_started_;
  const double progress = std::min(elapsed.count() / kCycle[*step_].seconds, 1.0);
  // Speeds up and slows down smoothly.
  const double travelled = (1.0 - std::cos(progress * M_PI)) / 2.0;
  for (std::size_t i = 0; i < joints_.size(); ++i) {
    joints_[i] = from_[i] + travelled * (to_[i] - from_[i]);
  }
  if (progress < 1.0) {
    return;
  }

  joints_ = to_;
  if (*step_ + 1 < kCycle.size()) {
    start_step(*step_ + 1);
    return;
  }
  std_msgs::msg::UInt32 count;
  count.data = ++cycles_;
  cycle_count_->publish(count);
  if (has_valid_target()) {
    start_step(0);
  } else {
    step_.reset();
    RCLCPP_WARN(get_logger(), "No recent target, holding the home pose");
  }
}

void ArmController::start_step(std::size_t step)
{
  step_ = step;
  step_started_ = Clock::now();
  from_ = joints_;
  to_ = kCycle[step].joints;
  if (kCycle[step].base == Base::kTowardsTarget && has_valid_target()) {
    to_[kBaseJoint] = target_bearing_;
  } else if (kCycle[step].base != Base::kFixed) {
    // Also when the target is no longer recent: finish the cycle where we are.
    to_[kBaseJoint] = from_[kBaseJoint];
  }
}

bool ArmController::has_valid_target() const
{
  return target_received_ && Clock::now() - *target_received_ <= kTargetTimeout;
}

void ArmController::publish_joint_states()
{
  sensor_msgs::msg::JointState message;
  message.header.stamp = joint_state_stamp();
  message.name.assign(kJointNames.begin(), kJointNames.end());
  message.position.assign(joints_.begin(), joints_.end());
  joint_states_->publish(message);
}

}  // namespace demo_pipeline
