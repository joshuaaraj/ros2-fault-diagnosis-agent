#ifndef DEMO_PIPELINE__QOS_OVERRIDES_HPP_
#define DEMO_PIPELINE__QOS_OVERRIDES_HPP_

#include "rclcpp/rclcpp.hpp"

namespace demo_pipeline
{

/// Policies that `qos_overrides` parameters may change on our topics.
/// `with_default_policies()` leaves out Durability, and rclcpp then ignores a
/// durability override without an error.
inline rclcpp::QosOverridingOptions qos_overrides()
{
  return rclcpp::QosOverridingOptions{
    rclcpp::QosPolicyKind::History,
    rclcpp::QosPolicyKind::Depth,
    rclcpp::QosPolicyKind::Reliability,
    rclcpp::QosPolicyKind::Durability,
  };
}

}  // namespace demo_pipeline

#endif  // DEMO_PIPELINE__QOS_OVERRIDES_HPP_
