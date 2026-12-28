#include "demo_pipeline/grasp_planner.hpp"

#include <chrono>
#include <cstdio>

#include "demo_pipeline/qos_overrides.hpp"

namespace demo_pipeline
{
namespace
{

constexpr char kBaseFrame[] = "panda_link0";
constexpr char kHandFrame[] = "panda_hand";
constexpr char kObjectFrame[] = "object";

constexpr double kMaxTransformAgeS = 0.5;

// How long to go without a message before saying so. Longer than start-up takes.
constexpr double kIdleS = 5.0;

}  // namespace

GraspPlanner::GraspPlanner(const rclcpp::NodeOptions & options)
: rclcpp::Node("grasp_planner", options),
  buffer_(get_clock()),
  // No extra thread: transforms and detections arrive on the node's own executor.
  listener_(buffer_, this, false),
  last_detections_(now()),
  last_target_(now())
{
  rclcpp::PublisherOptions publisher_options;
  publisher_options.qos_overriding_options = qos_overrides();
  publisher_ = create_publisher<geometry_msgs::msg::PoseStamped>(
    "/grasp_pose", rclcpp::QoS(10).reliable().durability_volatile(), publisher_options);

  rclcpp::SubscriptionOptions subscription_options;
  subscription_options.qos_overriding_options = qos_overrides();
  subscription_ = create_subscription<vision_msgs::msg::Detection2DArray>(
    "/detections", rclcpp::QoS(10).reliable().durability_volatile(),
    [this](const vision_msgs::msg::Detection2DArray & detections) {
      last_detections_ = now();
      on_detections(detections);
    },
    subscription_options);

  watchdog_ = create_wall_timer(std::chrono::seconds(1), [this]() {warn_if_idle();});
}

void GraspPlanner::on_detections(const vision_msgs::msg::Detection2DArray & detections)
{
  if (detections.detections.empty()) {
    problem_ = "no object was detected";
    return;
  }
  const auto object = fresh_transform(kObjectFrame);
  if (!object) {
    return;
  }
  const auto hand = fresh_transform(kHandFrame);
  if (!hand) {
    return;
  }

  geometry_msgs::msg::PoseStamped target;
  target.header = object->header;
  target.pose.position.x = object->transform.translation.x;
  target.pose.position.y = object->transform.translation.y;
  target.pose.position.z = object->transform.translation.z;
  // Reach the object without turning the hand.
  target.pose.orientation = hand->transform.rotation;
  publisher_->publish(target);
  last_target_ = now();
}

std::optional<geometry_msgs::msg::TransformStamped> GraspPlanner::fresh_transform(
  const std::string & frame)
{
  geometry_msgs::msg::TransformStamped transform;
  try {
    transform = buffer_.lookupTransform(kBaseFrame, frame, tf2::TimePointZero);
  } catch (const tf2::TransformException & error) {
    problem_ = error.what();
    return std::nullopt;
  }
  const double age = (now() - rclcpp::Time(transform.header.stamp)).seconds();
  if (age > kMaxTransformAgeS) {
    char text[32];
    std::snprintf(text, sizeof(text), "%.2f s old", age);
    problem_ = std::string("transform ") + kBaseFrame + " -> " + frame + " is " + text;
    return std::nullopt;
  }
  return transform;
}

void GraspPlanner::warn_if_idle()
{
  const double without_detections = (now() - last_detections_).seconds();
  const double without_target = (now() - last_target_).seconds();
  if (without_detections > kIdleS) {
    RCLCPP_WARN_THROTTLE(
      get_logger(), *get_clock(), 5000, "No detections received for %.1f s", without_detections);
  } else if (without_target > kIdleS) {
    RCLCPP_WARN_THROTTLE(
      get_logger(), *get_clock(), 5000, "No target published for %.1f s: %s",
      without_target, problem_.c_str());
  }
}

}  // namespace demo_pipeline
