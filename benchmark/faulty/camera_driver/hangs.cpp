// Blocks forever after 10 s. Its process lives on, so ROS still lists the node.
#include <chrono>
#include <fstream>
#include <memory>
#include <thread>

#include "demo_pipeline/camera_driver.hpp"

class HangingCameraDriver : public demo_pipeline::CameraDriver
{
protected:
  void capture() override
  {
    if (std::chrono::steady_clock::now() - started_ < std::chrono::seconds(10)) {
      demo_pipeline::CameraDriver::capture();
      return;
    }
    // Tells the harness when it hung: H8.yaml waits for this file. Nothing outside this container can see the file.
    std::ofstream("/tmp/hung").flush();
    while (true) {
      std::this_thread::sleep_for(std::chrono::hours(1));
    }
  }

private:
  const std::chrono::steady_clock::time_point started_{std::chrono::steady_clock::now()};
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<HangingCameraDriver>());
  rclcpp::shutdown();
  return 0;
}
