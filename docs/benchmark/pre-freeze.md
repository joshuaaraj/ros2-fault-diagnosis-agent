# Checks before the freeze

What [`scoring.md`](scoring.md#before-the-freeze) and [#45](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/45) ask for, done on 2026-12-30. **This file names scenarios and their faults. No diagnoser may be able to read it.**

| Check | Result |
|---|---|
| Healthy scenarios, 10 recordings each | No violation in 40 recordings |
| Injections, by hand with ROS tools | All 22 are as intended |
| Leak review | No leak found |
| No diagnoser on a hard scenario | Held |
| Scenarios repaired or dropped | None |
| Paid pilot and projected cost | Not needed: no paid model is used, so the cost is $0 |
| Trials and cuts | 5 trials per scenario. Only the reference model is cut |
| Freeze | Approved by the author on 2026-12-30, tagged `benchmark-v1` |

## What is frozen

The tag holds the code, rules, prompts, manifest and limits. These are the builds it was checked with, as `run_all.py` saves them in `plan.json`:

| | |
|---|---|
| Local model | `qwen3.5:9b`, build `56671c2ab9385f9cfcb404638e32cd62d88e3501d44822208363c010179a3c90` |
| Ollama | 0.30.11 |
| Tool image | `sha256:add423088b8599f9e003eb13cf122d1a8e39c29dc227ff241e287d2ec06bbc1d` |
| Pipeline image | `sha256:08e7190d3337fc766285d9e66a525e40f284690788a5c8abac85121f29925786` |
| Benchmark code | `f880e8960105162ca65e4d33a4788f4a4243cf3c2fe08fd141f66f9cd3c5ca72` |
| Manifest | `d54f7f97a6c88c640bcfb092532c3c882551b19dcd83ea70cc411b178c46b4c7` |
| Prompts | `87fbaeb45dbe28aeb38ffd4cad75dae9e9d17a6eeee264b1bcdf9ae78c19c7f6` |
| Limits | 12 turns, 30 tool calls, 4,096 output tokens per turn, 5 minutes, 32k context |

The benchmark's command is `python benchmark/run_all.py --frozen --skip reference`. On base scenario B5 with one trial, the same command without `--frozen` ran to the end without an API key.

**The reference model was cut** to avoid the cost of a paid API. The main comparison doesn't use it, but v1 can't say whether a stronger model would do better.

## Healthy scenarios

The rules found nothing, with and without the manifest. The worst values in all 10 recordings of each:

| | Limit | N1 | N2 | N3 | N4 |
|---|---|---|---|---|---|
| `/camera/image` | at least 25 Hz | 30.00 | 30.00 | 30.00 | 27.00 |
| `/detections` | at least 20 Hz | 30.00 | 30.00 | 29.93 | 27.00 |
| `/grasp_pose` | at least 20 Hz | 30.00 | 30.00 | 29.93 | 27.00 |
| `/joint_states` | at least 40 Hz | 50.00 | 50.00 | 50.00 | 50.00 |
| Age of `object` | at most 0.5 s | 0.046 s | 0.048 s | 0.047 s | 0.050 s |
| Age of the arm's frames | at most 0.5 s | 0.063 s | 0.065 s | 0.064 s | 0.064 s |

- No frame was over its limit for any part of a window, so the limits and the 10% rule stay. So does N4.
- **The 1 s default without a manifest** stays too: healthy frames are 15 times younger, and those of B9 and B10 are 2 s and up to 5 s old.
- **Several trials ran at the same time**, up to 13. The benchmark runs one, so this was the harder test.
- **One healthy launch was discarded**, of about 80: a frame got older than 0.5 s once in the pipeline's own test, which, unlike the tool, allows no exception. The cause is unknown. It happened while the most trials ran at once, and 36 repeats of that test, 4 at a time, all passed. The harness repeats such a trial.

## Injections

Each scenario was launched once more and looked at with `ros2 topic`, `ros2 node`, `ros2 param` and `tf2_echo`, without our recorder. The output is in [`ros-tools/`](pre-freeze/ros-tools/).

| Scenarios | Seen |
|---|---|
| B1, B2, N3 | The subscriber's changed QoS policy, and the publisher's normal one |
| B3, B4 | The subscription to the other topic, and none to the intended one |
| B5, B6 | The node is not listed, and its topic is silent |
| B7, B8, H6, N4 | 10.0, 10.0, 1.0 and 27.0 Hz |
| B9 | `object` is stamped 2.0 s late, `/detections` 0.004 s |
| B10 | A new transform of `panda_link1` every 5 s |
| H1, H2 | The topic is stamped 2.0 s late, at its normal rate |
| H3 | Camera at 15.0 Hz, detections at 5.0 Hz |
| H4 | Camera at 15.0 Hz, `object` stamped 2.0 s late, `/detections` 0.003 s |
| H5 | `/joint_states` at 10.0 Hz, a new `panda_link1` every 5 s |
| H7 | `/vision_node` instead of `/object_detector`, with the same topics |
| H8 | `/camera_driver` is listed, but sends nothing and doesn't list its parameters |
| N1, N2 | Normal rates and stamps; the extra node and its topic |

## Leak review

[`leaks.md`](pre-freeze/leaks.md) lists every difference from 10 recordings of N1 in nodes, topics, types, QoS, parameters, frames and log texts. It covers 3 recordings of each base scenario, 1 of each hard one and 10 of each healthy one. All are natural results of the change:

- **Parameters** differ only where the scenario sets one, or because the node is missing, hung, remapped or renamed. A real system would show the same.
- **Log texts** are only the pipeline's own: nodes that say their input stopped or a transform is old, and in H5 the arm that stops and starts again.
- **Faulty executables** (B9, H1, H2, H3, H4, H8) add no name, parameter or text.
- **Telling words** ("fault", "inject", "benchmark", "scenario" and scenario IDs) are in none of the 78 recordings.

**What tuning could have learned from hard scenarios:** their recordings and the ROS output above were made before the last changes to the prompts. The comparison was made after them, except for two later edits: the worked example was removed, and lists sent as JSON text are read in more places. The prompts' lines on slow input and old frames come from failures on B7, B9 and B10, but they also apply to hard scenarios.

## Tuning

Only base scenarios, and healthy ones for false alarms. The recordings are in `runs/tuning/`, which is not in the repo, and are never scored.

**The rules** needed no change: they were right on all 30 base and 40 healthy recordings with the manifest. Without it, as expected, they know less: they find no fault in B7 and B8, answer "I don't know" for B9 and B10, and can't name the missing node of B5 and B6.

**The local model** stays `qwen3.5:9b`. No other was tried.

**The prompts** were changed for mistakes seen in transcripts. Old and new had the same recordings and seeds:

| | Before | After |
|---|---|---|
| Hybrid, right of 30 | 26 | 25 |
| ... of which by falling back to the rules | 7 | 5 |
| LLM-only, right of 20 | 6 | 7 |
| LLM-only, no answer | 10 | 6 |
| LLM-only, right of 4 healthy | not run on all | 4 |

**The changes did not measurably improve the results.** The differences are too small to tell, and the recordings are the ones that the changes were made on. The version before the last, which differs mainly by the worked example below, got 27 and 8. The changes stay because each fixes a mistake seen in a transcript, not because of these numbers.

On these scenarios the rules alone (30 of 30) are better than the hybrid. All 5 wrong answers of the hybrid replaced a right one of the rules.

**Without the manifest**, on one recording of each scenario: the hybrid was right on 4 of 10 (2 by falling back), LLM-only on 2 of 10, and on 4 of 4 healthy ones. Both miss B7 and B8, as the rules do, and can't name the missing node of B5 and B6. Both were right on B10, where the rules answer "I don't know".

What changed:

- The prompt says when a topic is required, that several old frames of one node are one cause, which side of a QoS mismatch is at fault, that slow input or an old frame can slow a node down, and to be brief.
- `get_topic` says `messages_received_by_this_tool`, as the model took `messages_received` for what the subscriber got.
- A slow publisher that explains the rate of only one of its topics must name that topic. Lists sent as JSON text are read. The error for a violation that was left out says where it belongs.
- The hybrid no longer reports one cause for several frames as a rejection of the rules' cause for each.

**Tried and dropped:**

- **A worked example**, from a survey boat. On the same 30 runs (20 LLM-only, 10 hybrid), two versions that differ only in the example got 19 right with it and 15 without. But the next version, which also has it, got 16, and the original prompt, without it, 14. That doesn't show that it helps, so it is not in the prompt.
- **One reminder after a reply that was cut off**, instead of ending the run. It turned 12 LLM-only failures into 5 right and 7 wrong answers, and one right fallback of the hybrid into a wrong answer. The limits are unchanged.
