#include <memory>

#include "demo_pipeline/camera_driver.hpp"

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<demo_pipeline::CameraDriver>());
  rclcpp::shutdown();
  return 0;
}
