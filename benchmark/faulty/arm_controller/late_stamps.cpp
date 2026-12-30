// Stamps every joint state 2 s late.
#include <chrono>
#include <memory>

#include "demo_pipeline/arm_controller.hpp"

class LateArmController : public demo_pipeline::ArmController
{
protected:
  rclcpp::Time joint_state_stamp() override
  {
    return demo_pipeline::ArmController::joint_state_stamp() - std::chrono::seconds(2);
  }
};

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<LateArmController>());
  rclcpp::shutdown();
  return 0;
}
