# What Humble exposes to a read-only observer

Research for [issue 3](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/3), 25 December 2026. Terms follow `GLOSSARY.md`.

Each claim is labelled **docs**, **source** (a pinned commit on the Humble branch) or **observed** (see [Experiments](#experiments)).

## Short answer

- **A QoS mismatch is the only base fault the live graph can prove by itself.** A third party can read the relevant policies of every endpoint.
- **Remaps are invisible.** The observer sees final names only, so a wrong remap looks like two half-connected topics.
- **A dead node is visible only to an observer that was there before it died.** A node killed before the tool starts is simply absent. An observer already running sees it linger for about 20 s on Fast DDS or 10 s on Cyclone DDS.
- **A hung node stays in the graph.** It never left during a 32 s test, so presence does not mean the node works.
- **"Slow", "missing" and "wrong name" need an intended value.** It can come from the manifest, or be inferred from orphan topics, declared deadlines or logs.
- **Subscribing is not always harmless.** A stalled `RELIABLE` observer made a `KEEP_ALL` publisher block or fail. `BEST_EFFORT` never did, but it under-reports the rate of large messages.

## Signals by base fault

"Conclusive" means the signal proves the condition, not who caused it.

| Fault | Signal and API | Strength | Main blind spots |
|---|---|---|---|
| **QoS mismatch** | `get_publishers_info_by_topic` and `get_subscriptions_info_by_topic`, each pair passed to `qos_check_compatible` | **Conclusive** when it returns `ERROR` | It doesn't compare message types; history and depth are unknown on Fast DDS; which side is wrong needs intent |
| | Incompatible-QoS warning on `/rosout` | Conclusive while available | Gone after 10 s; absent if the node overrides the callback or disables rosout |
| **Wrong remap** | A topic with subscribers but no publisher, next to one with publishers but no subscriber, of the same type | Suggestive | The original name is never exposed; unused outputs and optional inputs look the same |
| | Node's endpoints compared with the manifest | Conclusive that the name is wrong, not that a remap did it | Needs a manifest |
| **Dead node** | Node seen earlier, now gone from `get_node_names_and_namespaces` | Conclusive that it left | Can't tell a crash from a shutdown; 10–20 s delay after a crash |
| | Expected node absent after discovery settles | Conclusive with a manifest, otherwise only suggested by orphan subscriptions | "Died" and "never started" look the same |
| | Node listed, but silent or not answering `get_parameters` | Suggests a hang | A busy executor looks the same |
| **Slow publisher** | Arrival rate and header-stamp spacing at a probe subscription | Rate conclusive only if loss is ruled out; "slow" needs a target | Loss, observer overload, inactive lifecycle nodes, event-driven topics |
| **Stale TF** | Age of each frame's newest stamp on `/tf` | Conclusive that the data is old; "too old" needs a threshold | Clock mismatch looks the same; the message doesn't name its publisher |

## QoS mismatch

- The endpoint-info calls return node name, namespace, type, GID and QoS for every endpoint on a topic ([source: `node.py` L1899][node-info]).
- The check covers reliability, durability, deadline, liveliness and lease duration ([source: `qos.cpp` L75][qos-check]; rules in [docs][qos-docs]). `ros2 doctor` runs it on every pair ([source][doctor]).
- **Observed on both middlewares:** a third-party node got `ERROR` for reliability, durability and deadline mismatches.
- Fast DDS discovery carries no history or depth ([source: `qos.hpp` L124][fast-qos]). **Observed:** `UNKNOWN`, depth 0. Cyclone DDS reported the real values.
- Incompatible-QoS *events* reach only the endpoints involved ([docs][qos-events]). By default, though, rclpy ([source][rclpy-event]) and rclcpp ([source][rclcpp-event]) log them as warnings, which reach `/rosout`.
- **Observed:** an observer present from the start received warnings from both endpoints. One joining 15 s after start received none, while the graph check still worked.
- **Self-contamination, observed:** an incompatible probe subscription makes the *target* log this warning about the observer.
- Types need their own check: a mismatch shows as differing `topic_type` values (**observed**).

## Wrong remap

- rcl expands and remaps the name first, then passes only the result to the middleware ([source: `publisher.c` L81–138][rcl-pub]).
- **Observed:** a publisher started with `-r /scan:=/scan_typo` appeared on `/scan_typo` only, and `/scan` had a subscriber but no publisher. A node renamed with `__node` and `__ns` appeared only under its new name.
- The remap arguments *are* readable in `/proc/<pid>/cmdline` (**observed** inside the same container). That is process inspection, not ROS introspection, and needs a shared PID namespace.
- The info calls apply the **observer's own** remap rules, although their docstring says they don't ([source: `node.py` L1893][node-remap]). Start the tool with no remaps.

## Dead node

**Observed** time until an already-running observer saw the node and its publisher disappear:

| Event | Fast DDS | Cyclone DDS |
|---|---|---|
| SIGINT or SIGTERM | 0.07 s | 0.07 s |
| SIGKILL | 20 s (4 samples, plus 2 with a custom lease) | 10 s (2 samples, plus 1) |
| SIGSTOP (process frozen) | 20 s | 10 s |
| Callback stuck, process alive | Still present when the 32 s run ended | Still present when the 32 s run ended |

- These match the default, configurable participant leases on Fast DDS ([source][fast-lease]) and Cyclone DDS ([source][cyc-lease]).
- **A new observer, started 2 s after the kill, never saw the killed or frozen nodes** (observed on both).
- Messages stop at once, so a listed but silent publisher may already be dead.
- If the publisher sets a liveliness lease, a compatible subscription hears sooner. **Observed:** a 1 s lease fired after 0.9–1.0 s, while the graph still took the full 10–20 s.
- CLI graph commands normally start a background daemon ([source][cli-strategy]) with a two-hour timeout ([source][cli-daemon]). `--no-daemon` avoids leaving one behind.

### Discovery delay

- **Observed, Fast DDS, 21 local nodes:** a new observer needed 1.0–2.1 s to see everything (8 trials). The first query usually returned nothing.
- Until then, up to 14 of 20 endpoints were named `_NODE_NAME_UNKNOWN_`, the placeholder used until the owning node is known ([source: `graph_cache.cpp` L540][graph-cache]).
- `ros2 --no-daemon` waits only 0.5 s by default ([source][cli-direct]), which would have been too short here.
- With Discovery Server v2, an ordinary observer sees only topics it shares; it must be a Super Client to see everything ([docs][ds]).

## Slow publisher: trusting a measured rate

An extra subscriber measures **what reached that subscriber**. It doesn't measure what was sent, nor what the real subscriber received.

| Observed case | Probe | Fast DDS | Cyclone DDS |
|---|---|---|---|
| Small messages at 5, 100 and 500 Hz | `BEST_EFFORT`, depth 5 | 5.0, 100.0, 500.0 | not run |
| 100 Hz, observer callback takes 30 ms | `BEST_EFFORT`, depth 5 | **32 Hz** | not run |
| 2 MB messages at 30 Hz | `BEST_EFFORT`, depth 5 | **19–28 Hz** | 30.0 |
| Same, from a `RELIABLE` publisher | `BEST_EFFORT`, depth 5 | **25–28 Hz** | 30.0 |
| Same, from a `RELIABLE` publisher | `RELIABLE`, depth 10 | 30.0 | 30.0 |

- `ros2 topic hz` always uses the best-effort sensor profile ([source: `hz.py` L278][hz]), so it can report a healthy large-message topic as slow.
- With a deep queue and a slow callback, arrivals read 32 Hz while header stamps showed the true 100 Hz. Stamps help only if the publisher sets them at send time and nothing was lost.
- rclpy's default executor discards the middleware's source timestamp before the callback ([source][executor]), although the lower-level take returns it ([source][take]).
- Topic Statistics is off by default, enabled per subscription, and documented as C++ only ([docs][stats]).

### Choosing the probe's QoS

- A compatible probe requests no more than each publisher offers ([docs][qos-docs]). `ros2 topic echo` picks `RELIABLE` or `TRANSIENT_LOCAL` only if every publisher offers it ([source][echo]).
- `BEST_EFFORT` plus `VOLATILE`, with no deadline or lease, is the least demanding request, and never held a publisher back in our tests.
- `RELIABLE` removes the large-message loss, but can disturb the target. **Observed** with a frozen `RELIABLE` observer on a `KEEP_ALL` publisher: on Fast DDS each publish blocked 0.1 s and some failed; on Cyclone DDS one publish blocked 9.9 s. A `KEEP_LAST` 10 publisher was unaffected.
- So a stalled `RELIABLE` probe can break the read-only rule, and on Fast DDS the observer can't check for `KEEP_ALL` because history is hidden.

### Silent is not always slow

An inactive lifecycle publisher is listed in the graph but sends nothing (**observed**; [source][lc-pub]). Without a lifecycle check it looks like a dead or stopped publisher.

## Stale TF

- `/tf` is volatile and `/tf_static` transient local ([source: `transform_listener.py`][tf-listener]). Static frames have no meaningful age: **observed**, they report 0.0.
- `Buffer.all_frames_as_yaml()` gives each frame's parent, rate, newest stamp and buffer length ([source][tf-yaml]). **Observed:** it identified the stopped, 5 s delayed and frozen-stamp frames. The rate is stored samples over their time span, so a stopped frame still showed 20 Hz. Age is the useful signal.
- **A successful lookup at "latest" doesn't prove freshness, and a failed one doesn't name the culprit.** The lookup uses the latest time common to the whole chain ([source: `buffer_core.cpp` L1073][tf-common]). When one link stopped, lookups through it began failing with an extrapolation error once the live link's 10 s cache ([source][tf-cache]) had moved on. Children of the stopped frame failed too. Check each parent–child link.
- A lookup at "now" fails even on a healthy tree (**observed**).
- `TFMessage` carries no publisher, and Python listeners record `default_authority` ([source][tf-listener]). With several `/tf` publishers, linking a stale frame to a node needs the manifest or elimination.
- `robot_state_publisher` copies the joint state's timestamp into moving-joint transforms ([source: L260–270][rsp]). Stale TF can therefore start upstream, in `/joint_states`.
- A new observer didn't receive a static frame whose publisher had been killed (**observed**). It can therefore report a frame missing that existing listeners still have.
- Age compares the header stamp with the observer's clock, so both must use the same time source.

## Supporting sources

| Source | What it adds | Limits |
|---|---|---|
| `/rosout` | Node name, level and text; recent errors before a crash | Late joiners get history only with a `TRANSIENT_LOCAL` subscription, and only from the last 10 s ([source][rosout]). **Observed:** joining at 5 s got the log, at 20 s didn't. |
| `/diagnostics` | Self-reported `OK`, `WARN`, `ERROR` or `STALE` with key–values ([source][diag-msg]) | Only from nodes that publish it; `diagnostic_updater` defaults to every 1 s ([source][diag-upd]). It is the node's own claim. |
| Parameters | Configured rates, frame names and `use_sim_time`, through read-only services | Shows configuration, not behaviour. The call runs on the target's executor. **Observed:** a hung node's service was "ready" but the call timed out, so a timeout is needed. |
| Lifecycle state | `<node>/get_state` separates inactive from broken; nodes are found by that service ([source][lc-api]) | `transition_event` is volatile, so a late observer gets no past transitions (**observed**). |

## Fast DDS and Cyclone DDS compared

| Topic | Fast DDS | Cyclone DDS |
|---|---|---|
| Crash visible after (default) | 20 s | 10 s |
| Endpoint history and depth | Hidden | Visible |
| Large messages, best-effort probe | Lost 5–36% in our runs | No loss in our runs |
| Loopback without multicast | Worked with 22 processes | **Observed:** nine processes ran, then further nodes failed to start. Consistent with the default participant-index cap of 9 ([source][cyc-index]) |

The QoS check, remap, `/rosout` history and lifecycle results were the same on both.

## Not verified

- Everything ran on one host, in one container, with loopback only and mostly Python nodes. Bridged networks, several containers and heavy load may change delays and loss.
- Loss figures come from 6 s runs: they show that loss happens, not how often.
- Discovery delay, small-message rates and TF behaviour weren't measured on Cyclone DDS. The link between its startup failures and the index cap is inferred.
- Simulated time, `/diagnostics` traffic, liveliness mismatches, daemon memory and Discovery Server weren't tested.

## Experiments

Run in throwaway containers from a local Humble image with `--network none`. Versions: rclpy 3.3.22, rmw_fastrtps_cpp 6.2.11, Fast DDS 2.6.12. For Cyclone DDS, the official packages (rmw_cyclonedds_cpp 1.3.6, Cyclone DDS 0.10.5) were unpacked and mounted. Source links are Humble branch heads and may differ slightly from the installed versions.

[node-info]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/rclpy/node.py#L1899
[node-remap]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/rclpy/node.py#L1893
[rclpy-event]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/rclpy/qos_event.py#L183
[executor]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/rclpy/executors.py#L400
[take]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/src/rclpy/subscription.cpp#L135
[lc-pub]: https://github.com/ros2/rclpy/blob/df8e2ebd1a9d6a5d6ded2ee28305d0f8d3641c60/rclpy/rclpy/lifecycle/publisher.py#L31
[rclcpp-event]: https://github.com/ros2/rclcpp/blob/b54525b36c4afc75c33193ed81f092c23075d541/rclcpp/src/rclcpp/subscription_base.cpp#L268
[qos-check]: https://github.com/ros2/rmw_dds_common/blob/e26ba1079886c5598614172db0b27526aa6af07d/rmw_dds_common/src/qos.cpp#L75
[graph-cache]: https://github.com/ros2/rmw_dds_common/blob/e26ba1079886c5598614172db0b27526aa6af07d/rmw_dds_common/src/graph_cache.cpp#L540
[qos-docs]: https://docs.ros.org/en/humble/Concepts/Intermediate/About-Quality-of-Service-Settings.html#qos-compatibilities
[qos-events]: https://docs.ros.org/en/humble/Concepts/Intermediate/About-Quality-of-Service-Settings.html#qos-events
[doctor]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2doctor/ros2doctor/api/qos_compatibility.py
[fast-qos]: https://github.com/ros2/rmw_fastrtps/blob/e86bd8efc354c8c331a639c9c268ff3c5b738276/rmw_fastrtps_shared_cpp/include/rmw_fastrtps_shared_cpp/qos.hpp#L124
[rcl-pub]: https://github.com/ros2/rcl/blob/afa9ce7b33e1b7ba7bd4e3a2e09bd98d388616de/rcl/src/rcl/publisher.c#L81-L138
[rosout]: https://github.com/ros2/rcl/blob/afa9ce7b33e1b7ba7bd4e3a2e09bd98d388616de/rcl/include/rcl/logging_rosout.h#L31
[fast-lease]: https://github.com/eProsima/Fast-DDS/blob/e147b3d54d02053bba371de946a05446430432e9/include/fastdds/rtps/attributes/RTPSParticipantAttributes.h#L251-L257
[cyc-lease]: https://github.com/eclipse-cyclonedds/cyclonedds/blob/abb064e35b6fbc79554c255ff8b371333e87b029/docs/manual/options.md#L109
[cyc-index]: https://github.com/eclipse-cyclonedds/cyclonedds/blob/abb064e35b6fbc79554c255ff8b371333e87b029/docs/manual/options.md#L118
[cli-strategy]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2cli/ros2cli/node/strategy.py#L35
[cli-daemon]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2cli/ros2cli/daemon/__init__.py#L68
[cli-direct]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2cli/ros2cli/node/direct.py#L22
[hz]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2topic/ros2topic/verb/hz.py#L278
[echo]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2topic/ros2topic/verb/echo.py#L126
[lc-api]: https://github.com/ros2/ros2cli/blob/0466d476bec79d98c4c7425b30517289f630ae20/ros2lifecycle/ros2lifecycle/api/__init__.py
[ds]: https://docs.ros.org/en/humble/Tutorials/Advanced/Discovery-Server/Discovery-Server.html
[stats]: https://docs.ros.org/en/humble/Concepts/Intermediate/About-Topic-Statistics.html
[tf-listener]: https://github.com/ros2/geometry2/blob/2a812484587119f209de0726f938bfde993ef39f/tf2_ros_py/tf2_ros/transform_listener.py
[tf-yaml]: https://github.com/ros2/geometry2/blob/2a812484587119f209de0726f938bfde993ef39f/tf2/src/buffer_core.cpp#L1224
[tf-common]: https://github.com/ros2/geometry2/blob/2a812484587119f209de0726f938bfde993ef39f/tf2/src/buffer_core.cpp#L1073
[tf-cache]: https://github.com/ros2/geometry2/blob/2a812484587119f209de0726f938bfde993ef39f/tf2/include/tf2/buffer_core.hpp#L73
[rsp]: https://github.com/ros/robot_state_publisher/blob/8b5af4f31e0f754c7c262eb487ccd3956cb788cc/src/robot_state_publisher.cpp#L260-L270
[diag-msg]: https://github.com/ros2/common_interfaces/blob/humble/diagnostic_msgs/msg/DiagnosticStatus.msg
[diag-upd]: https://github.com/ros/diagnostics/blob/fd2cadb99587fbddbc9c566003b5b9270f7bd3ab/diagnostic_updater/include/diagnostic_updater/diagnostic_updater.hpp#L372
