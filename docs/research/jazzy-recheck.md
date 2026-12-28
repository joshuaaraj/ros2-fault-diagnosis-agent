# Rechecking the Humble findings on Jazzy

Research for [issue 24](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/24), 28 December 2026. Terms follow [GLOSSARY.md](../../GLOSSARY.md).

Claims are labelled **observed** (measured here on Jazzy), **source** or **docs** (read only). Humble values come from issues 3, 14 and 17; Humble was not rerun.

## Short answer

- **The Humble findings hold on Jazzy**, with a few details to correct.
- **The C++ probe is not needed for v1.** A Python probe on Jazzy reads correct sequence numbers from raw messages. It lost nothing on a stand-in for the demo pipeline, using about 21% of one CPU core.
- **Python has one gap: it can't tell which publisher sent a message.** This matters only on topics with several publishers. On `/tf`, splitting by child frame got round it.
- **Without shared IPC, node names disappear too, not just data.** On Fast DDS the tool would see no nodes, so node checks must also be "not run".
- **Scenario B2 needs an explicit opt-in.** `with_default_policies()` does not let `qos_overrides` change durability.
- **No tool we found covers all five faults on Jazzy with a named root cause.** ROS Graph Debugger comes close: it can flag all five as separate failures.

| # | Finding | Humble | Jazzy (observed) | Verdict |
|---|---|---|---|---|
| A1 | Graph shows endpoint QoS; mismatch is provable; only final names visible | Yes; Fast DDS hides history and depth | Same | Holds |
| A2 | Discovery of 21 nodes, Fast DDS | 1.0–2.1 s (8 trials) | 1.1–2.7 s (8 trials) | Holds, slightly longer |
| A3 | Killed node leaves a running observer's graph | Fast DDS 20 s, Cyclone DDS 10 s | Fast DDS 18.0–19.6 s, Cyclone DDS 4.6–9.6 s (9 kills each) | Holds as upper limits |
| A3 | Observer started 2 s after the kill | Never sees it | Never saw it (18 of 18) | Holds |
| A4 | A stalled `RELIABLE` subscriber can block a `KEEP_ALL` publisher | Yes, both | Yes, both, if its process is frozen | Holds, now more precise |
| A5 | Probe with shared network but no shared IPC | 0 messages | 0 messages on Fast DDS (4 runs); all of them on Cyclone DDS | Holds on Fast DDS |
| A6 | Rate corrected for the probe's own loss | 74 of 440 received, 30.0 Hz | 75 of 441–443 received, 30.0 Hz (6 runs) | Holds on Fast DDS |
| A7 | Header stamp read without a full decode | 2 s late read as 2.0002 s | 2.0005 s (Python), 2.0008 s (C++) | Holds |
| A8 | Hung node stays listed; parameter call times out | Yes, after 27 s | Yes, after about 35 s | Holds |
| A9 | `qos_overrides` changes a subscriber's QoS and shows as a parameter | Yes | Yes, if the node opts in to that policy | Holds, with a condition |
| A10 | `/rosout` has file, function and line; history for late joiners | Yes; last 10 s | Yes; got it at 5 s, not at 20 s | Holds |
| B | Python probe can measure its own loss | No | Yes on Fast DDS | **Changed** |
| C | `robot_state_publisher` and the Panda package | Read in source, not run | Work as planned; 0.2 Hz gives one transform every 5.0 s | Holds |
| D | No tool covers all five faults with a named root cause | None found on Humble | None found on Jazzy | Holds |

## A. Repeated experiments

### A1. What the graph shows

- **Observed on both middlewares, one run each:** a third-party node read every endpoint's QoS and got `ERROR` for a best-effort publisher with a reliable subscriber. Other kinds of mismatch weren't repeated.
- Fast DDS showed history `UNKNOWN` and depth 0. Its discovery data still doesn't carry them ([source][fast-qos]). Cyclone DDS showed the real values.
- Remapped topics and nodes appeared under their new names only.
- Both endpoints of the mismatch logged an incompatible-QoS warning on `/rosout`.

### A2. Discovery

- **Observed, Fast DDS, 21 Python nodes:** 1.05, 1.11, 1.52, 2.70, 2.71, 2.72, 2.72 and 2.72 s until every node and publisher was visible and named.
- Until then, up to 60 publishers were named `_NODE_NAME_UNKNOWN_`.
- Cyclone DDS took 0.02 s or less (4 trials) and ran all 21 nodes on loopback. On Humble it failed after nine.
- Issue 17's rule (quiet for 2 s, at least 3 s, at most 10 s) still fits, but the 3 s minimum has little to spare.

### A3. Killed nodes

- Kills were made 5–14 s after start, because the delay depends on when the node last announced itself. This explains Cyclone DDS's wide spread.
- The results fit the default leases: 20 s on Fast DDS, renewed every 3 s ([source][fast-lease]), and 10 s on Cyclone DDS ([docs][cyc-lease]).
- Issue 14's 30 s wait remains long enough.

### A4. Stalled subscribers

Publisher: `RELIABLE`, 500 Hz, 9 kB images. One run per cell.

| Subscriber | Publisher | Fast DDS | Cyclone DDS |
|---|---|---|---|
| Reliable, `KEEP_LAST` 10, process frozen (SIGSTOP) | `KEEP_ALL` | 100 blocked calls of about 0.1 s, 99 failed | One call blocked 10.0 s |
| Same | `KEEP_LAST` 5 | No effect | No effect |
| Reliable, `KEEP_LAST` 10, callback never runs | `KEEP_ALL` | No effect | No effect |
| Reliable, **`KEEP_ALL`**, callback never runs | `KEEP_ALL` | 83 calls blocked and failed | No effect |
| Best effort, frozen or never runs | `KEEP_ALL` | No effect | No effect |

- So a reliable probe is a risk if its process freezes, or if it asks for `KEEP_ALL` itself.
- The block starts only once the publisher's history fills. A first attempt at 100 Hz, with a subscriber that wasn't frozen, showed nothing.
- Best effort is still the safe choice.

### A5. Separate containers

- **Fast DDS, network only:** both the Python and C++ probes received nothing and printed no error.
- **The graph was broken too (3 runs).** The image publisher was listed with its QoS, but its node name was `_NODE_NAME_UNKNOWN_`, the node list was empty, and a parameter service looked ready but never answered. This lasted as long as we waited: 10 s in two runs, 4 s in the third.
- With `--ipc container:<target>`, all of this worked.
- **Cyclone DDS** worked with the network alone: 451 of 451 messages, and correct names.

### A6. Loss correction

- Fast DDS fills the sequence number from the publisher's own count ([source][fast-take]). The test publisher also wrote its own counter into each message: **the two matched on every image received, in every Python run on Fast DDS**.
- **Cyclone DDS gives no sequence numbers** ([source][cyc-take]). `rclpy` returns `None`. In C++ the field holds a "not supported" marker, which must be checked or it looks like real data. Loss can't be measured there.

### A7. Header stamps

Both probes read the stamp from fixed positions in the raw bytes: 4 for a message that starts with a header, 8 for `/tf`. This assumes little-endian encoding. A type whose header isn't first needs its own position or a full decode.

### A8. Hung node

A C++ node blocked in a callback after 5 s. An observer started about 35 s later still listed it on both middlewares. `list_parameters` looked ready but got no answer within 2 s. One run each.

### A9. `qos_overrides`

- **Reliability** changed with the default opt-in.
- **Durability did not, and nothing reported it.** `QosOverridingOptions::with_default_policies()` covers only history, depth and reliability. The source is the same on [Jazzy][override] and [Humble][override-h].
- Listing `Durability` explicitly made it work on both middlewares, and the override then appeared as a parameter.

### A10. `/rosout`

- C++ and Python messages carried the file path, function and line ([source][rosout-c]). `rclcpp`'s own QoS warnings show `rclcpp`'s path, not the node's.
- History is still 10 s ([source][rosout-h]). One run per middleware.

## B. Can the probe be written in Python?

**Yes. For v1, on Fast DDS with 320×240 images, the C++ probe is not needed.**

`rclpy` passes a callback with two arguments a dictionary holding `publication_sequence_number` and `source_timestamp`, and this works with `raw=True` ([source][rclpy-take]). A callback that can also be called with one argument silently gets no info ([source][rclpy-cb]).

### Results

Fast DDS, 15 s windows, probe in its own container with shared network and IPC, best effort, depth 5. CPU is a share of one core. "Sent" is the span of sequence numbers from the first to the last message received; the publisher's own log agreed with it. Every corrected rate was 30.0 Hz.

| Case | Probe | Received of sent | CPU |
|---|---|---|---|
| 320×240, 30 Hz (3 runs each) | Python | 451/451 in all three | 4.3–5.5% |
| | C++ | 450/450, 450/450, 451/451 | 1.9–2.1% |
| Same, 200 ms sleep per message (3 runs each) | Python | 75/443 | 0.9–1.0% |
| | C++ | 75/441 | 0.6–0.7% |
| 2.1 MB, 30 Hz (3 runs each) | Python | 439, 432, 427 of 450 | 22.5–24.0% |
| | C++ | 425/451, 420/451, 436/450 | 14.5–15.1% |
| Same, reliable publisher (3 runs) | Python | 398/449, 422/450, 440/449 | 19.2–23.3% |
| 2.1 MB, 200 ms sleep (1 run each) | Python | 75/444 | 2.7% |
| | C++ | 75/443 | 2.4% |

Large images are still lost with either language (2–11%), so the loss isn't caused by Python. Correction still gave the true rate.

### Every topic at once

One probe process subscribed to six topics, about 187 messages per second: the image, two 30 Hz stand-ins for `/detections` and `/grasp_pose`, `/joint_states` at 50 Hz, a slow counter, and `/tf` from both the real `robot_state_publisher` and a stand-in detector.

| Probe | Normal load | CPU | 20 ms sleep per message |
|---|---|---|---|
| Python | No loss (7 runs) | 18–23% | Every topic still measured correctly, except mixed `/tf` (3 runs) |
| C++ | No loss (4 runs) | 5.1–5.5% | Some topics got 0 or 1 message (3 runs) |

The C++ starvation may come from our test loop, which calls `spin_once` repeatedly. It isn't evidence against C++, but shows that an overloaded probe can make a healthy topic look silent.

### The gap: several publishers on one topic

- Sequence numbers count per publisher. C++ also gets the publisher's ID ([source][rmw-gid]); `rclpy` leaves it out ([source][rclpy-take]).
- **Observed on `/tf`:** Python received all 700 messages from two publishers, but the mixed numbers gave a meaningless count of 450–561 sent.
- **Workaround, observed (3 runs):** grouping by each message's first child frame gave 30.0 and 16.67 Hz, also under overload. It fails if one publisher varies its first frame, or two share it.
- For any other topic with several publishers, Python can count the publishers in the graph and mark loss as unmeasurable.
- `/tf` has no minimum rate in the manifest, and no other pipeline topic has two publishers, so v1's rate rules aren't affected.

**When C++ would be worth it:** loss-corrected rates on arbitrary topics with several publishers, or many large topics at once.

## C. The demo pipeline's stock parts

**Panda description.** `ros-jazzy-moveit-resources-panda-description` 3.1.0 installs from the Jazzy apt repository (10 MB installed) with no RViz dependency. Its `panda.urdf` loaded in `robot_state_publisher`, which then published the arm's transforms. The camera wrapper URDF doesn't exist yet and wasn't tested.

**`publish_frequency`.** It limits how often incoming joint states are turned into transforms ([source][rsp-freq]). The logic is the same as on [Humble][rsp-h]; the two files differ only in log lines. **Observed** with 50 Hz joint states:

| Setting | `/tf` rate | Runs |
|---|---|---|
| 20 Hz (default) | 16.67 Hz | 4 at normal load |
| 0.2 Hz (B10, H5) | One transform every 5.0 s | 2, plus 2 where only the message count was checked |

The default gives 16.67 Hz, not 20, because the node can only publish when a joint state arrives, every 20 ms. A 15 s window holds about three transforms at 0.2 Hz, as issue 17 assumed.

**QoS, observed**, and matching the source ([node][rsp-qos], [transforms][tf-qos]):

| Topic | `robot_state_publisher` is | Reliability | Durability |
|---|---|---|---|
| `/tf` | Publisher | Reliable | Volatile |
| `/tf_static` | Publisher | Reliable | Transient local |
| `/robot_description` | Publisher | Reliable | Transient local |
| `/joint_states` | Subscriber | Best effort | Volatile |

Passing the URDF as a file argument still works but logs a warning that it will be removed, so the launch file should set the `robot_description` parameter.

## D. Existing tools on Jazzy

**The claim holds on Jazzy, as "none found".** `ros2 doctor` was run on one QoS mismatch and reported it, without node names. Every other entry is from source or docs.

| Tool | Jazzy | Change since the prior-art note |
|---|---|---|
| `ros2 doctor` | Yes | Same five checks ([source][doctor]) |
| ROSA | Yes, by its [README][rosa]; its CI job for ROS 2 is Humble | None |
| RAI | [Yes][rai] | None |
| ros-mcp-server | [Yes][rmcp]; its integration tests include Jazzy | None |
| wise-vision/ros2_mcp | [Yes][wv] | None |
| ros2_medkit | [Yes][mk], and [packaged][mk-distro]; the graph watchdog still needs a source build | Stale TF [still not delivered][mk-wd]; no rate check |
| ROS Graph Debugger | [Yes][rgd]; CI covers Jazzy | See below |
| RobotOps | [No][ro], Lyrical only | None |
| ros2-detective | [Yes][det], its only target | None |
| DDS AutoDiag | [Yes][dds], its main target | None |
| `nav2_doctor` | [Yes][n2d], in CI; its README still lists "a live Jazzy test" as to do | Newer commits; still Nav2-specific |

So every tool that supported Humble also states Jazzy support, except some of `nav2_doctor`'s sibling tools: `tf_audit` and the MCP server document Humble only.

**ROS Graph Debugger is closer than the earlier note said.** Its `rgd assert` command checks a running system against required nodes, required topics and minimum rates ([source][rgd-assert]). With its QoS and stale-TF issues, it can flag all five faults on Jazzy. It reports them as separate failures: it doesn't link the two halves of a remap or separate root causes from symptoms. Its nearest thing to a cause is a "likely bottleneck", which it calls a candidate for investigation ([source][rgd-analysis]).

**New tools found:**

| Tool | Jazzy | What it lacks |
|---|---|---|
| [TopicForge][tf] | Yes; its [Dockerfile][tf-docker] uses Jazzy | Ranked findings for QoS, stale TF, orphans and unresponsive nodes; no expected nodes or slow-topic check in `diagnose` |
| [FlightOps doctor][fo] (closed beta) | Shown in its example | Lists QoS, remap and silent publishers, but no slow publisher, dead node or stale TF. Web page only |
| [rosdoctor][rd] (first released 27 December) | Not stated | Live checks for QoS, one-sided topics and TF structure; no dead node, rate or TF age |
| [ROS Supervisor][rs] | No, Humble | README claims QoS, rates and missing TF; no root cause claimed |
| [connection_inspector][ci] | [Packaged][mk-distro] | QoS and silent links only |
| [ros2-dynamic-rca-monitor][rca] | Build steps use Jazzy | Missing publishers only; calls its root-cause work ongoing research |

## Not tested

- **Real pipeline nodes.** They don't exist yet, so message contents and sizes of `/detections` are stand-ins, and three of the stand-in topics came from one process.
- **A busy machine.** Load average was below 1.5 on 16 threads each time we looked. Up to 18 test containers ran at once, kept apart by network or ROS domain, which may add some noise to the timings.
- **Simulated time**, several hosts, and SIGSTOP or clean shutdown of a node.
- **Discovery, TF and multi-topic probing on Cyclone DDS**, beyond what is stated.
- **Tool accuracy.** Search results may miss tools, and private ones weren't examined.
- **Why** the graph loses node names without shared IPC. We saw it but didn't trace the cause.

## Earlier decisions to correct

| Issue | Statement | Replacement |
|---|---|---|
| 17 | "C++ can read it but `rclpy` can't, so the tool has a small C++ probe beside its Python code." | On Jazzy `rclpy` can read it, so the probe is Python. Where a topic has several publishers, loss is unmeasurable, except on `/tf`, which is split by child frame. |
| 17 | "The tool received nothing on any topic, although publishers are listed. All rate and age checks are not run" | Node, endpoint-name and parameter checks are also not run. On Fast DDS without shared IPC the node list is empty and publishers have unknown names, so the rules would otherwise report every node dead. |
| 14 | "`qos_overrides` launch option; our nodes always opt in" (used by B1, B2, N3) | Nodes must list `Durability` explicitly. The default opt-in leaves it out, and B2 would silently inject nothing. Issue 8 repeats the statement. |
| 3 | "a running observer sees the node for about 20 s more (Fast DDS) or 10 s (Cyclone DDS)" | Up to 20 s and up to 10 s. On Jazzy: 18.0–19.6 s and 4.6–9.6 s. |
| 3 | "A stalled `RELIABLE` probe blocked a `KEEP_ALL` publisher" | True when the probe's process is frozen, or on Fast DDS when the probe itself uses `KEEP_ALL`. A reliable `KEEP_LAST` probe that is only slow did not block it. |
| 8 | "built from the public `ros:humble` image" and "`ros-humble-moveit-resources-panda-description`" | `ros:jazzy` and `ros-jazzy-moveit-resources-panda-description`. This follows from issue 12. |
| 2 | "RAI targets Jazzy; the other two support Humble." and "no tool that covers all five faults on Humble with a named root cause" | All three support Jazzy, and the gap also holds there. Add that ROS Graph Debugger can flag all five as separate failures. The prior-art note's "no live 'expected node is missing' issue" should mention `rgd assert --require-node`. |

Issue 24's own wording, "a stalled `KEEP_ALL` subscriber can block a publisher", is only the Fast DDS case above. The block needs a `KEEP_ALL` *publisher*.

No other decision in issues 2, 3, 8, 14 or 17 was contradicted by what we tested. The 30 s wait, best-effort probes, the 15 s window and removing source locations from `/rosout` all stand.

## Experiments

Scripts are in [jazzy-recheck/](jazzy-recheck/).

| Script | Covers |
|---|---|
| `Dockerfile` | Test image, built as `jazzy-recheck:local` |
| `graph_case.sh NAME RMW TEST` | A1–A4, A8–A10; the tests are in `graph_tests.sh` |
| `netonly_case.sh ID RMW` | Graph with and without shared IPC (A5) |
| `probe_case.sh` | One probe on one image topic (A5–A7, B); set `OUT` to a results folder |
| `pipeline_case.sh` | One probe on every topic (B, C) |

- **Machine:** Intel i7-11800H, 16 threads, Ubuntu 20.04 host, Docker 28.1.1.
- **Image:** `ros:jazzy@sha256:87607f86c5b50042f4f0c966554e0e0b8ebf31b95834b7fd37855a81995be363`.
- **Networks:** graph tests used loopback only. Probe tests used an internal Docker network, a ROS domain per case and Docker's default 64 MB of shared memory.
- **Packages:** rclpy 7.1.13, rclcpp 28.1.24, rcl 9.2.12, rmw_fastrtps_cpp 8.4.6, Fast DDS 2.14.8, rmw_cyclonedds_cpp 2.2.4, Cyclone DDS 0.10.5, robot_state_publisher 3.3.4, tf2_ros 0.36.23, Panda description 3.1.0.
- Source links for ROS packages are Jazzy branch heads on 28 December 2026 and may differ slightly from the installed versions.

[fast-qos]: https://github.com/ros2/rmw_fastrtps/blob/ad40bafb05286c7c973cc358484fb6928eb904bf/rmw_fastrtps_shared_cpp/include/rmw_fastrtps_shared_cpp/qos.hpp#L129
[fast-take]: https://github.com/ros2/rmw_fastrtps/blob/ad40bafb05286c7c973cc358484fb6928eb904bf/rmw_fastrtps_shared_cpp/src/rmw_take.cpp#L55-L59
[cyc-take]: https://github.com/ros2/rmw_cyclonedds/blob/b70b71b0816fbe88c579782ec8756dae40af220a/rmw_cyclonedds_cpp/src/rmw_node.cpp#L3289-L3290
[fast-lease]: https://github.com/eProsima/Fast-DDS/blob/v2.14.8/include/fastdds/rtps/attributes/RTPSParticipantAttributes.h#L257-L263
[cyc-lease]: https://github.com/eclipse-cyclonedds/cyclonedds/blob/0.10.5/docs/manual/options.md#L109
[override]: https://github.com/ros2/rclcpp/blob/7c1ae1907a37719620ea0424fb581e65e6b06adb/rclcpp/src/rclcpp/qos_overriding_options.cpp#L46
[override-h]: https://github.com/ros2/rclcpp/blob/b54525b36c4afc75c33193ed81f092c23075d541/rclcpp/src/rclcpp/qos_overriding_options.cpp
[rosout-c]: https://github.com/ros2/rcl/blob/a8c02c9b5143cfcab540c66507a7ca885748137a/rcl/src/rcl/logging_rosout.c#L349-L353
[rosout-h]: https://github.com/ros2/rcl/blob/a8c02c9b5143cfcab540c66507a7ca885748137a/rcl/include/rcl/logging_rosout.h#L33-L44
[rclpy-take]: https://github.com/ros2/rclpy/blob/8028a6c349422046bac87c650652b02817e3cd28/rclpy/src/rclpy/subscription.cpp#L134-L187
[rclpy-cb]: https://github.com/ros2/rclpy/blob/8028a6c349422046bac87c650652b02817e3cd28/rclpy/rclpy/subscription.py
[rmw-gid]: https://github.com/ros2/rmw/blob/8cb94a87cf3f4049abe2d563af893517bf336930/rmw/include/rmw/types.h#L714
[rsp-freq]: https://github.com/ros/robot_state_publisher/blob/d1b994d2d2eb19e4d2886be57211114134f25b50/src/robot_state_publisher.cpp#L333-L341
[rsp-qos]: https://github.com/ros/robot_state_publisher/blob/d1b994d2d2eb19e4d2886be57211114134f25b50/src/robot_state_publisher.cpp#L129-L148
[rsp-h]: https://github.com/ros/robot_state_publisher/blob/8b5af4f31e0f754c7c262eb487ccd3956cb788cc/src/robot_state_publisher.cpp
[tf-qos]: https://github.com/ros2/geometry2/blob/1e031f4af5c3575e66a9b2630639d2b53f6cb6c0/tf2_ros/include/tf2_ros/qos.hpp#L46-L70
[doctor]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/setup.py
[rosa]: https://github.com/nasa-jpl/rosa/blob/ec777da5905aa1d6f78dda92cdc0b8172a328445/README.md
[rai]: https://github.com/RobotecAI/rai/blob/0b19ba94a1c6420113b4767396b588e02f53656f/README.md
[rmcp]: https://github.com/robotmcp/ros-mcp-server/blob/476591ac058f58cae810cc775e50b51f8d3d757c/README.md
[wv]: https://github.com/wise-vision/ros2_mcp/blob/4f287b046977a86a3862d9840359cd91dca4a1c6/README.md
[mk]: https://github.com/selfpatch/ros2_medkit/blob/0b3d3457891da4b59bc4d39741dee2402e8af733/README.md
[mk-wd]: https://github.com/selfpatch/ros2_medkit/blob/0b3d3457891da4b59bc4d39741dee2402e8af733/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md
[mk-distro]: https://github.com/ros/rosdistro/blob/2470d29dd396f23948c76950fd7a530473216dc7/jazzy/distribution.yaml
[rgd]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md
[rgd-assert]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/assertions.py
[rgd-analysis]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py
[ro]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md
[det]: https://github.com/Prer1n1/ros2-detective/blob/0597350657bf813a83bc8f3a4515d183e78e3e67/README.md
[dds]: https://github.com/Animesh2507/dds-autodiag/blob/f36b89f86bca16530989a25b32563dc2f3f643ba/README.md
[n2d]: https://github.com/darshmenon/nav2_doctor/blob/1f0f008dc8f36b5b436f04f6ca52364b08623216/README.md
[tf]: https://github.com/yaniswav/TopicForge/blob/eedbe37e02a3aaf08c63837cff245cca20ee8bc5/docs/TOOLS.md
[tf-docker]: https://github.com/yaniswav/TopicForge/blob/eedbe37e02a3aaf08c63837cff245cca20ee8bc5/Dockerfile
[fo]: https://flightops.dev/doctor
[rd]: https://github.com/devanshgupta5007-code/rosdoctor/blob/8afa4f26a5c8cbea99babdadf099b88ea9e3bd72/src/rosdoctor/doctor.py
[rs]: https://github.com/PratyushPro2001/ros_supervisor/blob/31ef51472d1666b9248be038fab8f80121899f23/README.md
[ci]: https://github.com/ksatyaki/ros2_node_inspector/blob/b7fcfc9d9a045d69bc934bcfd22acea4a98f44d8/README.md
[rca]: https://github.com/iBlazeX/ros2-dynamic-rca-monitor/blob/70a3b60a02ceaea70f5912cfaaa4941133c11f4e/README.md
