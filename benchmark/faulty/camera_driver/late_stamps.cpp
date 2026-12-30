// Stamps every image 2 s late.
#include <chrono>
#include <memory>

#include "demo_pipeline/camera_driver.hpp"

class LateCameraDriver : public demo_pipeline::CameraDriver
{
protected:
  rclcpp::Time image_stamp() override
  {
    return demo_pipeline::CameraDriver::image_stamp() - std::chrono::seconds(2);
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<LateCameraDriver>());
  rclcpp::shutdown();
  return 0;
}
