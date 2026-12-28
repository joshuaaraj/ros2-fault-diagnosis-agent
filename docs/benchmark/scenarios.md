# Benchmark scenarios and predictions

The v1 benchmark has 22 scenarios: 10 base, 8 hard and 4 healthy. All run on the demo pipeline, with the same manifest. Terms are defined in [`GLOSSARY.md`](../../GLOSSARY.md); the pipeline is described in [#8](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/8). Scoring and the decision rule are in [`scoring.md`](scoring.md).

The predictions were written before any rules, prompts or pipeline code existed, and before any model was tried. They are not edited afterwards, including the wrong ones.

**This file contains the answers. No diagnoser may be able to read it.**

## What counts as a scenario

A base or hard scenario must meet the first three conditions. A hard scenario must also meet the fourth.

1. Every root cause is one of the five base faults.
2. It breaks a manifest limit or stops the pick-and-place cycles.
3. A careful human using only the tool's permitted evidence could name every root cause.
4. We can state in one sentence why the rules should fail.

The root cause is the injected fault. Anything that would recover once it was fixed is a symptom. A scenario has two root causes only if two faults were injected and fixing either one leaves the other. An answer names each fault's type and location.

## The rules being predicted against

The predictions assume independent checks for each fault, plus one general step: using the publishers and subscribers in the manifest, a violation downstream of another is treated as a symptom. No rule is written for a particular hard scenario.

The pipeline contains a loop: `/arm_controller` → `/joint_states` → `/robot_state_publisher` → `/tf` → `/grasp_planner` → `/grasp_pose` → `/arm_controller`. Inside it, "furthest upstream" can be undefined.

The manifest must list the publishers and subscribers of `/tf`. Without them, the planner's silence during a stale-TF fault looks like a second fault.

## Base scenarios

Prediction: the rules and the hybrid get all 10 right.

| ID | Fault | Location | What is changed |
|---|---|---|---|
| B1 | QoS mismatch | `/object_detector` on `/camera/image` | Subscriber asks for reliable; publisher is best effort |
| B2 | QoS mismatch | `/arm_controller` on `/grasp_pose` | Subscriber asks for transient local; publisher is volatile |
| B3 | Wrong remap | `/object_detector` | Subscribes to `/camera/image_raw` instead of `/camera/image` |
| B4 | Wrong remap | `/arm_controller` | Subscribes to `/target_pose` instead of `/grasp_pose` |
| B5 | Dead node | `/camera_driver` | Killed |
| B6 | Dead node | `/grasp_planner` | Killed |
| B7 | Slow publisher | `/camera_driver` on `/camera/image` | 10 Hz; minimum is 25 Hz |
| B8 | Slow publisher | `/arm_controller` on `/joint_states` | 10 Hz; minimum is 40 Hz |
| B9 | Stale TF | `/object_detector` | Object transform stamped 2 s late |
| B10 | Stale TF | `/robot_state_publisher` | Publishes moving frames only every 5 s; limit is 0.5 s |

## Hard scenarios

Prediction: the rules get all 8 wrong. The hybrid, using a local 4-9B model, gets 4 right.

| ID | Root cause | Why the rules should fail | Hybrid | Why |
|---|---|---|---|---|
| H1 | Stale TF from `/arm_controller`: `/joint_states` stamped 2 s late | Rates look normal, so they blame `/robot_state_publisher`, which only copies the stamp | Right | Checking the age of the input's stamps settles it |
| H2 | Stale TF from `/camera_driver`: `/camera/image` stamped 2 s late | Rates look normal, so they blame `/object_detector`, which only copies the stamp | Right | As H1 |
| H3 | Slow publisher at `/camera_driver` (15 Hz), and slow publisher at `/object_detector` (5 Hz) | They dismiss the detector as a symptom, but 15 Hz input doesn't explain 5 Hz output | Wrong | Two faults |
| H4 | Slow publisher at `/camera_driver` (15 Hz), and stale TF from `/object_detector` (stamped 2 s late) | They dismiss the stale TF, but a slow camera can't cause a 2 s delay | Wrong | Two faults |
| H5 | Slow publisher at `/arm_controller` (10 Hz), and stale TF from `/robot_state_publisher` (every 5 s) | They dismiss the stale TF, or can't order the loop | Wrong | Two faults |
| H6 | Slow publisher at `/arm_controller`: `/joint_states` at 1 Hz | Everything in the loop looks bad, so nothing is furthest upstream | Wrong | Needs reasoning about timing around a loop |
| H7 | Wrong remap: the detector runs under another node name | They report a dead node, although its topics still flow | Right | The unlisted node has the missing node's exact topics |
| H8 | Dead node: `/camera_driver` is hung but still listed | They see the node, so they report a slow publisher at 0 Hz | Right | The node is listed, but its parameter calls time out |

The two-fault predictions follow RoboDx, where the best agent solved only 10 of 50 two-fault tasks ([#5](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/5)).

If time runs short, cut H5 first, then H2: each closely repeats another scenario. Keep at least 6.

## Healthy scenarios

Prediction: no false alarms from the rules or the hybrid. For the hybrid, this is the weakest prediction; N2 and N4 are the likeliest to fail.

| ID | Condition |
|---|---|
| N1 | Normal pipeline |
| N2 | An extra, unlisted node and topic |
| N3 | `/grasp_planner` subscribes to `/detections` as best effort: differs from the manifest, but compatible |
| N4 | Camera at 27 Hz: below its normal 30 Hz, above the minimum of 25 Hz |

If healthy trials show that N4 sometimes dips below the limit, adjust it before the freeze.

## Predicted headline

The hybrid beats the rules on 4 scenarios and loses on none. An exact two-sided sign test gives p = 0.125, so the predicted headline is **no detectable difference**. At least 6 wins and no losses would be needed for p < 0.05.

## Rules for running and reporting

- **Tuning:** rules and prompts are built and tuned on base and healthy scenarios only. Before the freeze, hard scenarios are run only to check injection, without any diagnoser. The author wrote both the rules and the scenarios, so was not blind to them; the README says so.
- **A wrong prediction moves nothing.** The scenario stays in its group, the wrong prediction is reported, and neither the rules nor the scenario is changed to restore it.
- **A scenario that doesn't work**, before the freeze, can be repaired or dropped only for failing one of the first three conditions, never because of how a diagnoser performed. Record the reason here. If fewer than 6 hard scenarios remain, add a replacement that meets all four conditions, and commit its prediction before any diagnoser runs on it.
- **After the freeze**, a broken scenario is excluded for every variant, and the README says so.
- **Reporting:** base, hard and healthy results are always shown separately, and any combined score appears beside all three. The hard scenarios were chosen to defeat the rules, so a hybrid win there shows it helps on such cases, not in general. The README says so.
- **Without a manifest:** the exploratory run uses the 10 base and 4 healthy scenarios. It is the first run to cut.
