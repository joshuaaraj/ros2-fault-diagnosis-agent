#include <memory>

#include "demo_pipeline/grasp_planner.hpp"

int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  rclcpp::spin(std::make_shared<demo_pipeline::GraspPlanner>());
  rclcpp::shutdown();
  return 0;
}
