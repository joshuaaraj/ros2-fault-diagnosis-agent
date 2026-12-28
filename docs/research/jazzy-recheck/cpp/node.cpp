// Test node: image publisher (with ground-truth log), and a subscriber that opts in to qos_overrides.
// header.frame_id carries the publisher's own message counter, so a probe can check sequence numbers.
#include <chrono>
#include <cstdio>
#include <thread>
#include "rclcpp/rclcpp.hpp"
#include "sensor_msgs/msg/image.hpp"
using Image = sensor_msgs::msg::Image;
int main(int argc, char ** argv)
{
  setvbuf(stdout, nullptr, _IOLBF, 0);
  rclcpp::init(argc, argv);
  auto n = std::make_shared<rclcpp::Node>("cam");
  int w = n->declare_parameter("width", 320), h = n->declare_parameter("height", 240);
  double rate = n->declare_parameter("rate", 30.0);
  bool reliable = n->declare_parameter("reliable", false), all = n->declare_parameter("keep_all", false);
  double late = n->declare_parameter("late_s", 0.0), hang = n->declare_parameter("hang_after_s", 0.0);
  std::string log = n->declare_parameter("log", "");
  bool durability = n->declare_parameter("opt_in_durability", true);
  bool listen = n->declare_parameter("listen", false);
  if (listen) {
    rclcpp::SubscriptionOptions o;
    // with_default_policies() covers history, depth and reliability only
    using K = rclcpp::QosPolicyKind;
    o.qos_overriding_options = durability ?
      rclcpp::QosOverridingOptions({K::History, K::Depth, K::Reliability, K::Durability}) :
      rclcpp::QosOverridingOptions::with_default_policies();
    auto s = n->create_subscription<Image>("image", rclcpp::QoS(5), [](Image::ConstSharedPtr) {}, o);
    RCLCPP_WARN(n->get_logger(), "listener up");
    rclcpp::spin(n);
    return 0;
  }
  rclcpp::QoS q(all ? 1 : 5);
  if (all) {q.keep_all();}
  reliable ? q.reliable() : q.best_effort();
  auto p = n->create_publisher<Image>("image", q);
  Image m;
  m.width = w; m.height = h; m.encoding = "rgb8"; m.step = w * 3; m.data.assign(w * h * 3, 7);
  FILE * f = log.empty() ? nullptr : fopen(log.c_str(), "w");
  if (f) {setvbuf(f, nullptr, _IOLBF, 0);}
  RCLCPP_WARN(n->get_logger(), "camera up");
  auto t0 = n->now();
  uint64_t i = 0;
  auto timer = n->create_wall_timer(std::chrono::duration<double>(1.0 / rate), [&] {
      if (hang > 0 && (n->now() - t0).seconds() > hang) {
        printf("HANG %.3f\n", n->now().seconds());
        for (;;) {std::this_thread::sleep_for(std::chrono::seconds(1));}
      }
      m.header.stamp = n->now() - rclcpp::Duration::from_seconds(late);
      m.header.frame_id = std::to_string(++i);
      int64_t a = n->now().nanoseconds();
      std::string err;
      try {p->publish(m);} catch (const std::exception & e) {err = "FAIL"; rcutils_reset_error();}
      int64_t b = n->now().nanoseconds();
      if (f) {fprintf(f, "%lu %ld %.3f %s\n", i, a, (b - a) / 1e6, err.c_str());}  // counter, send ns, publish() ms
    });
  rclcpp::spin(n);
}
