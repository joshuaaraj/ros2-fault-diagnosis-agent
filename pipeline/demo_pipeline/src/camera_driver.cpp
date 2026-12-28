#include "demo_pipeline/camera_driver.hpp"

#include <array>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <memory>
#include <stdexcept>
#include <utility>

#include "demo_pipeline/qos_overrides.hpp"

namespace demo_pipeline
{
namespace
{

constexpr int kWidth = 320;
constexpr int kHeight = 240;

// Ideal pinhole camera looking straight down. /object_detector assumes the same
// image centre, focal length and distance to the table.
constexpr double kFocalLengthPx = 277.0;
constexpr double kTableDistanceM = 1.0;

constexpr int kSquarePx = 16;
constexpr double kSecondsPerPosition = 4.0;

struct Position
{
  double x;
  double y;
};

// Metres from the optical axis, in the camera's optical frame.
constexpr std::array<Position, 5> kPositions{{
  {-0.20, -0.10}, {0.15, 0.05}, {-0.05, 0.12}, {0.22, -0.08}, {0.00, 0.00},
}};

using Colour = std::array<std::uint8_t, 3>;
constexpr Colour kTable{120, 120, 120};
constexpr Colour kSquare{220, 40, 40};

int first_pixel(double metres, int image_size)
{
  const double centre = image_size / 2.0 + kFocalLengthPx * metres / kTableDistanceM;
  return static_cast<int>(std::lround(centre - kSquarePx / 2.0));
}

}  // namespace

CameraDriver::CameraDriver(const rclcpp::NodeOptions & options)
: rclcpp::Node("camera_driver", options)
{
  rcl_interfaces::msg::ParameterDescriptor descriptor;
  descriptor.description = "Images published per second";
  descriptor.read_only = true;
  const double frame_rate = declare_parameter("frame_rate", 30.0, descriptor);
  if (!(frame_rate > 0.0)) {
    throw std::invalid_argument("frame_rate must be greater than 0");
  }

  rclcpp::PublisherOptions publisher_options;
  publisher_options.qos_overriding_options = qos_overrides();
  publisher_ = create_publisher<sensor_msgs::msg::Image>(
    "/camera/image", rclcpp::QoS(5).best_effort().durability_volatile(), publisher_options);

  timer_ = create_wall_timer(
    std::chrono::duration<double>(1.0 / frame_rate), [this]() {capture();});
}

rclcpp::Time CameraDriver::image_stamp()
{
  return now();
}

void CameraDriver::capture()
{
  auto image = std::make_unique<sensor_msgs::msg::Image>();
  image->header.stamp = image_stamp();
  image->header.frame_id = "camera_optical_frame";
  image->width = kWidth;
  image->height = kHeight;
  image->encoding = "rgb8";
  image->step = kWidth * 3;

  const auto jumps = static_cast<std::size_t>(now().seconds() / kSecondsPerPosition);
  const Position & position = kPositions[jumps % kPositions.size()];
  const int left = first_pixel(position.x, kWidth);
  const int top = first_pixel(position.y, kHeight);

  image->data.reserve(image->step * kHeight);
  for (int row = 0; row < kHeight; ++row) {
    for (int col = 0; col < kWidth; ++col) {
      const bool in_square =
        row >= top && row < top + kSquarePx && col >= left && col < left + kSquarePx;
      const Colour & colour = in_square ? kSquare : kTable;
      image->data.insert(image->data.end(), colour.begin(), colour.end());
    }
  }
  publisher_->publish(std::move(image));
}

}  // namespace demo_pipeline
