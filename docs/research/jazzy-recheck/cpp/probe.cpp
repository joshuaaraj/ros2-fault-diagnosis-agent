// C++ probe, the counterpart of probe.py. Usage: probe WINDOW_S SLEEP_MS TOPIC=TYPE...
#include <sys/resource.h>
#include <cstring>
#include <map>
#include <set>
#include <thread>
#include "rclcpp/rclcpp.hpp"
#include "rclcpp/serialization.hpp"
struct S {uint64_t n = 0, first = 0, last = 0; int64_t t0 = 0, t1 = 0;};
int main(int argc, char ** argv)
{
  rclcpp::init(argc, argv);
  double window = atof(argv[1]); int sleep_ms = atoi(argv[2]);
  auto n = std::make_shared<rclcpp::Node>("probe_cpp",
      rclcpp::NodeOptions().enable_rosout(false).start_parameter_services(false));
  std::map<std::string, std::map<std::string, S>> st;
  std::map<std::string, double> age;
  std::vector<rclcpp::GenericSubscription::SharedPtr> subs;
  bool on = false;
  rclcpp::SubscriptionOptions o;
  for (int i = 3; i < argc; i++) {
    std::string a = argv[i]; auto e = a.find('=');
    std::string t = a.substr(0, e), ty = a.substr(e + 1);
    int off = ty == "tf2_msgs/msg/TFMessage" ? 8 : ty == "std_msgs/msg/UInt32" ? -1 : 4;  // first stamp, after the CDR header
    subs.push_back(n->create_generic_subscription(t, ty, rclcpp::QoS(5).best_effort(),
      [&, t, off](std::shared_ptr<const rclcpp::SerializedMessage> m, const rclcpp::MessageInfo & mi) {
        if (!on) {return;}
        auto & r = mi.get_rmw_message_info();
        std::string g(reinterpret_cast<const char *>(r.publisher_gid.data), 16);
        auto & s = st[t][g];
        if (!s.n) {s.first = r.publication_sequence_number; s.t0 = r.source_timestamp;}
        s.n++; s.last = r.publication_sequence_number; s.t1 = r.source_timestamp;
        if (off > 0) {
          const uint8_t * b = m->get_rcl_serialized_message().buffer;
          int32_t sec; uint32_t ns; memcpy(&sec, b + off, 4); memcpy(&ns, b + off + 4, 4);
          age[t] = n->now().seconds() - (sec + ns * 1e-9);
        }
        if (sleep_ms) {std::this_thread::sleep_for(std::chrono::milliseconds(sleep_ms));}
      }, o));
  }
  rclcpp::executors::SingleThreadedExecutor ex; ex.add_node(n);
  auto spin = [&](double s) {
      auto end = std::chrono::steady_clock::now() + std::chrono::duration<double>(s);
      while (std::chrono::steady_clock::now() < end) {ex.spin_once(std::chrono::milliseconds(50));}
    };
  spin(3.0);
  on = true;
  int64_t w0 = n->now().nanoseconds();
  rusage u0, u1; getrusage(RUSAGE_SELF, &u0);
  spin(window);
  getrusage(RUSAGE_SELF, &u1);
  int64_t w1 = n->now().nanoseconds();
  auto cpu = [](rusage & u) {return u.ru_utime.tv_sec + u.ru_stime.tv_sec + (u.ru_utime.tv_usec + u.ru_stime.tv_usec) * 1e-6;};
  printf("{\"probe\":\"cpp\",\"w0\":%ld,\"w1\":%ld,\"cpu_pct\":%.1f,\"topics\":{", w0, w1, 100 * (cpu(u1) - cpu(u0)) / ((w1 - w0) * 1e-9));
  bool c = false;
  for (auto & [t, pubs] : st) {
    printf("%s\"%s\":[", c ? "," : "", t.c_str()); c = true; bool d = false;
    for (auto & [g, s] : pubs) {
      if (s.last == RMW_MESSAGE_INFO_SEQUENCE_NUMBER_UNSUPPORTED) {s.first = s.last = 0; s.t1 = s.t0;}
      printf("%s{\"n\":%lu,\"expected\":%lu,\"rate\":%.2f,\"t0\":%ld,\"t1\":%ld,\"stamp_age\":%.4f}", d ? "," : "", s.n, s.last - s.first + 1,
        s.t1 > s.t0 ? (s.last - s.first) / ((s.t1 - s.t0) * 1e-9) : 0.0, s.t0, s.t1, age[t]); d = true;
    }
    printf("]");
  }
  printf("}}\n");
}
