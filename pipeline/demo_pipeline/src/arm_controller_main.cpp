#include <memory>

#include "demo_pipeline/arm_controller.hpp"

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<demo_pipeline::ArmController>());
  rclcpp::shutdown();
  return 0;
}
