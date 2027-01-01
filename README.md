# ROS 2 fault diagnosis

**A read-only ROS 2 fault-diagnosis tool that measures whether its LLM beats its own rules.**

> **No detectable difference: the LLM fixed none of the scenarios the rules got wrong.**
>
> Rules reviewed by a local LLM, against the rules alone, on 18 faulty scenarios: 0 wins, 1 loss, p = 1.000. [Results](#results)

<img src="film/video.gif" width="800" alt="A silent, captioned video of 60 seconds. A simulated robot arm picks and places. It is started again with one wrong topic name, and stops, although every node is up. The tool watches for 15 seconds, and reports four failed checks with one root cause: /object_detector has a wrong remap of /camera/image. A person fixes it, and the arm moves again. Then comes a hard benchmark scenario, where the rules and the LLM's review both end with the same wrong answer, and the results: the LLM fixed none of the scenarios the rules got wrong.">

Your robot stopped, and nothing says why. Give this tool a description of the intended system, and it names the root cause and shows its evidence. It knows five common ROS 2 Jazzy faults: a dead node, a QoS mismatch, a wrong remap, a slow publisher and stale TF.

[Try it](#try-it) with Docker. It needs no GPU, and by default no LLM.

## What it prints

One topic name is wrong in a launch file. The arm parks, but all five nodes are up. This is the whole report of the rules, from the first trial of benchmark scenario B3:

```text
Diagnosed: /object_detector has a wrong remap of /camera/image (suspected).
Blamed by: the rules
What to do: find where /object_detector gets the wrong name; it could be a remap or the code, and this evidence can't tell which.

Evidence
  M7 (confirmed): /object_detector does not subscribe to /camera/image, but subscribes to /camera/image_raw
     measured: absent, expected: present
     manifest: topics./camera/image.subscribers: /object_detector

Should recover once this is fixed
  M24 (confirmed): /detections is silent, although /object_detector answers parameter calls
  M25 (confirmed): /grasp_pose is silent, although /grasp_planner answers parameter calls
  M28 (confirmed): object never arrived

Not in the manifest, and not a fault: topics /camera/image_raw, /robot_description

Checks: 4 failed, 47 passed
```

Four checks failed, from one root cause. "Confirmed" means that the evidence proves it, and "suspected" that it only fits. The benchmark doesn't score these labels.

## Where the LLM belongs

The LLM only gets the part that needs judgement, and the benchmark checks whether it earns even that.

| Step | Done by | Why |
|---|---|---|
| Measure rates, QoS, nodes and frame ages | Code | These have right answers |
| Decide whether a limit is broken | Code | It's a comparison with the manifest, the description of the intended system |
| Separate root cause from symptom | Rules, then the LLM if you turn it on | Rules can be confidently wrong; the LLM can look up more and overrule them |
| Change the robot | Nobody | The tool is read-only |

### Did it earn its place?

**No. On this evidence, run the rules alone**, which is what the tool does by default. The LLM fixed nothing that the rules got wrong, and it sometimes replaced their right answer with a wrong one:

- **B10, stale TF from `/robot_state_publisher`:** wrong in 3 of 5 trials, which lost the scenario. Each time it also blamed `/grasp_planner`, which only showed a symptom. The other 2 trials were right only because the LLM failed and the rules' answer was used.
- **B2, a QoS mismatch at `/arm_controller`:** wrong in 2 of 5 trials, where it blamed the other side of the connection.

This doesn't show that the two are equal, as 18 scenarios are too few for that. It was also one small local model, `qwen3.5:9b`. **v1 can't tell whether a stronger model would do better**: the [run with one](docs/benchmark/scoring.md#the-reference-model) was left out before the freeze, to avoid its cost.

## Results

The benchmark has 22 scenarios: 10 base ones with a single ordinary fault, 8 hard ones chosen to defeat the rules, and 4 healthy ones. Each ran 5 times, and all three variants diagnosed the same recordings:

- **Rules-only:** the default.
- **Hybrid:** the LLM reviews the rules' answer, and has the last word.
- **LLM-only:** the LLM gets the same measurements, but not what the rules made of them.

An answer is correct only if it names every root cause and nothing else. A scenario is right with at least 3 correct trials of 5.

| Scenarios right | Rules-only | Predicted | Hybrid | Predicted | LLM-only |
|---|---|---|---|---|---|
| Base | 10 of 10 (72-100%) | 10 | 9 of 10 (60-98%) | 10 | 2 of 10 (6-51%) |
| Hard | 1 of 8 (2-47%) | 0 | 1 of 8 (2-47%) | 4 | 0 of 8 (0-32%) |
| Healthy | 4 of 4 (51-100%) | 4 | 4 of 4 (51-100%) | 4 | 4 of 4 (51-100%) |

- **The intervals are only a rough guide.** They are 95% Wilson intervals, but the scenarios were chosen, not sampled.
- **The test:** hybrid against rules-only on the base and hard scenarios gives 0 wins and 1 loss (B10), p = 1.000 in an exact two-sided sign test. We predicted 4 wins and 0 losses, p = 0.125. The [decision rule](docs/benchmark/scoring.md#the-decision-rule) that picks the result sentence was fixed before the run.
- **LLM-only** had 0 wins and 9 losses against the rules, and 0 wins and 8 losses against the hybrid. In 40 of its 110 diagnoses it gave no valid answer.
- **The hybrid fell back on the rules' answer** in 20 of its 110 diagnoses, because the LLM failed.
- **Healthy scenarios don't show that the LLM is safe.** The hybrid and the rules always tie on them: if no check fails, the LLM isn't asked, and if one does, it can't take that back.

### Every scenario, beside its prediction

✓ is right and ✗ is wrong, with the correct trials out of 5. **Bold** marks a wrong prediction. None was made for LLM-only.

| Scenario | Rules-only | Predicted | Hybrid | Predicted | LLM-only |
|---|---|---|---|---|---|
| B1: QoS mismatch at the detector | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 0/5 |
| B2: QoS mismatch at the arm controller | ✓ 5/5 | ✓ | ✓ 3/5 | ✓ | ✗ 2/5 |
| B3: wrong remap at the detector | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 1/5 |
| B4: wrong remap at the arm controller | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 1/5 |
| B5: dead camera | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 2/5 |
| B6: dead planner | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 4/5 |
| B7: slow camera | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 0/5 |
| B8: slow joint states | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 5/5 |
| B9: stale TF from the detector | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✗ 1/5 |
| B10: stale TF from the state publisher | ✓ 5/5 | ✓ | ✗ 2/5 | **✓** | ✗ 0/5 |
| H1: joint states stamped late | ✗ 0/5 | ✗ | ✗ 0/5 | **✓** | ✗ 0/5 |
| H2: images stamped late | ✗ 0/5 | ✗ | ✗ 0/5 | **✓** | ✗ 0/5 |
| H3: slow camera and slow detector | ✗ 0/5 | ✗ | ✗ 0/5 | ✗ | ✗ 0/5 |
| H4: slow camera and stale TF | ✗ 0/5 | ✗ | ✗ 0/5 | ✗ | ✗ 0/5 |
| H5: slow arm and stale TF | ✗ 0/5 | ✗ | ✗ 0/5 | ✗ | ✗ 0/5 |
| H6: joint states at 1 Hz | ✗ 0/5 | ✗ | ✗ 0/5 | ✗ | ✗ 0/5 |
| H7: detector under another name | ✗ 0/5 | ✗ | ✗ 0/5 | **✓** | ✗ 0/5 |
| H8: camera hung, but still listed | ✓ 5/5 | **✗** | ✓ 5/5 | ✓ | ✗ 2/5 |
| N1: normal | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 5/5 |
| N2: extra node and topic | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 5/5 |
| N3: harmless QoS difference | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 4/5 |
| N4: camera at 27 Hz, within its limit | ✓ 5/5 | ✓ | ✓ 5/5 | ✓ | ✓ 4/5 |

No trial was discarded, no scenario was left out, and nothing changed after the [freeze](docs/benchmark/scoring.md#before-the-freeze).

### Check it yourself

- **Method:** [scoring and the decision rule](docs/benchmark/scoring.md), and the [checks before the freeze](docs/benchmark/pre-freeze.md)
- **Predictions:** [every scenario, and why we expected each result](docs/benchmark/scenarios.md), written before the rules, the prompts and the pipeline
- **Results:** [the scorer's full output](docs/benchmark/results/results.md), including counts of each kind of mistake and a small run without a manifest
- **Recordings, reports and transcripts:** all are in [one archive](docs/benchmark/results/data.tar.xz), with [how to unpack and score it again](docs/benchmark/results/README.md#score-it-again)
- **Code:** the [benchmark](benchmark/README.md), and the frozen version, [`benchmark-v1`](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/tree/benchmark-v1)

## Try it

You need only Docker and git, not ROS or a GPU. This starts the demo pipeline, a small pick-and-place-style system, and breaks it as in the report above.

1. Get the code and build both images:

   ```sh
   git clone https://github.com/joshuaaraj/ros2-fault-diagnosis-agent.git
   cd ros2-fault-diagnosis-agent
   docker build -t demo-pipeline pipeline
   docker build -t fault-diagnosis tool
   mkdir -p runs
   ```

2. Start the healthy pipeline, and give it 10 s to come up:

   ```sh
   docker run -d --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline
   sleep 10
   ```

3. Diagnose it. After about 20 s, this prints `No fault found.`

   ```sh
   docker run --rm --init --network container:demo-pipeline --ipc container:demo-pipeline \
     -v "$PWD/pipeline/manifest.yaml:/work/manifest.yaml:ro" -v "$PWD/runs:/work/runs" \
     fault-diagnosis run --manifest manifest.yaml
   ```

4. Inject the fault: start the pipeline again, with the detector listening to the wrong topic.

   ```sh
   docker rm -f demo-pipeline
   docker run -d --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline \
     ros2 launch demo_pipeline pipeline.launch.py \
     object_detector_args:="-r /camera/image:=/camera/image_raw"
   sleep 10
   ```

5. Repeat the command of step 3. It now blames `/object_detector`, as in the report above.

6. Clean up:

   ```sh
   docker rm -f demo-pipeline
   ```

**More to try:** [other faults](pipeline/README.md#launch-options), [an LLM](tool/README.md#let-a-local-llm-review-the-rules), or [MoveIt 2's own demo](moveit/README.md), a system that this project didn't write.

**On your own system,** the tool's container must share both network and IPC with it. Without shared IPC, the tool receives no messages. The [tool's README](tool/README.md) covers this, how to write a manifest, and what the tool can say without one.

## How it works

```mermaid
flowchart LR
  S["Running system"] -- "watched for 15 s" --> R["Recording"]
  R --> C["Checks and rules"]
  M["Manifest"] --> C
  C --> A["Report"]
  C -. "hybrid, if a check failed" .-> L["LLM"]
  L -.-> A
```

The tool watches the running system once, for 15 s, and saves a recording. Every diagnosis is made from it. Code checks the recording against the manifest, and rules follow the flow of data to separate the root cause from its symptoms.

In the hybrid, the LLM then looks through the same recording. It can't take new measurements or change those that were made. If it fails, you get the rules' answer.

## What this doesn't show

- **One small system.** Every benchmark result comes from a five-node demo pipeline written for this project. Its arm moves, but doesn't really grasp anything.
- **Not the limit of rules in general.** These rules deliberately get little: rates, QoS, nodes and frame ages, and whether a node answers a parameter call. So their failures on H1, H2 and H7 don't show that no rule could solve them.
- **H8 was predicted for weaker rules.** The plan gave them only the first four. The fifth was [added later](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/issues/57), before the freeze, and it is how they solved H8.
- **One author wrote both the rules and the scenarios**, so wasn't blind to them. The rules and prompts were tuned only on base and healthy scenarios, but recordings of the hard ones [already existed](docs/benchmark/pre-freeze.md#leak-review) when the prompts were last changed.
- **The hard scenarios were chosen to defeat the rules.** Their score says nothing about how often such faults happen.
- **Not why trials differ.** Each trial had a new recording and a new LLM seed, so the benchmark can't cleanly tell which of them changed an answer.
- **Not how good the reasoning is.** Only the root causes are scored, not the evidence or the explanation.
- **Large images aren't tested.** The camera sends 320×240 pixels.
- **It must run while the failure is happening.** It sees only its own 15 s.

## In this repo

- [`tool/`](tool/README.md): records and diagnoses a running system. It never depends on the benchmark.
- [`pipeline/`](pipeline/README.md): the demo system.
- [`benchmark/`](benchmark/README.md): injects faults into the pipeline and scores the tool.
- [`moveit/`](moveit/README.md): tries the tool on MoveIt 2's own demo.
- [`film/`](film/README.md): records this README's video.
- [`GLOSSARY.md`](GLOSSARY.md): what the terms mean.

## Existing tools

Checked on 31 December 2026, in each tool's own code and documentation at the version in the last row. "Part" means that it covers only some cases, or shows only a symptom. "No" means that we found no such check there.

| | This tool | `ros2 doctor` | ros2_medkit | ROS Graph Debugger | RobotOps |
|---|---|---|---|---|---|
| QoS mismatch | Yes | [Yes][doc-qos], but only `--report` names the nodes | [Yes][mk-qos] | [Yes][rgd-qos] | [No][ro-qos], it only shows reliability and durability |
| Wrong remap | Yes | [Part][doc-topic]: warns of each one-sided topic | [Part][mk-orphan]: by default, only names one character apart | [Part][rgd-topic]: reports each one-sided topic | [Yes][ro-nodes], from its manifest |
| Dead node | Yes | [Part][doc-topic]: warns of its one-sided topics | [Yes][mk-dead], if it saw the node alive | [Part][rgd-assert]: a separate command checks for nodes you name | [Yes][ro-nodes], from its manifest |
| Slow publisher | Yes | [No][doc-checks] | [Part][mk-rate]: needs another node to publish the rates | [Yes][rgd-rate], given a minimum rate | [Yes][ro-rate], from its manifest |
| Stale TF | Yes | [No][doc-checks] | [No][mk-codes], only a reserved fault code | [Yes][rgd-tf] | [Yes][ro-tf] |
| Names a root cause | Yes, but [not always the right one](#results) | [No][doc-checks] | [Part][mk-corr]: by rules you write that link fault codes | [Part][rgd-bottleneck]: a likely bottleneck | [Yes][ro-diag] |
| Uses an LLM | Optional | [No][doc-checks] | Optional, through [MCP][mk-mcp] | Optional, through [MCP][rgd-mcp] | [Always][ro-model], a local one |
| ROS 2 versions | Jazzy | [Every one][doc-readme]; we checked Jazzy's | [Humble, Jazzy, Lyrical][mk-readme] | [Humble, Jazzy][rgd-readme] | [Lyrical only][ro-limits] |
| Version checked | This repo | [0.32.14][doc-checks] | [`48a7d25`][mk-commit], after 0.8.0 | [`1994d33`][rgd-commit], after [0.5.0][rgd-changelog] | [`260797f`][ro-commit], no releases |

This tool's "Yes" assumes a manifest. [Without one](tool/README.md#without-a-manifest) it mostly only suspects.

### What they do better

- **`ros2 doctor`** [comes with ROS 2][doc-readme]. It also checks the [network, platform and packages][doc-checks], which this tool doesn't.
- **ros2_medkit** keeps watching, where this tool sees only 15 s. It saves [a snapshot and a rosbag][mk-features] when a fault happens. Its watchdog needs no manifest, and also catches [changed parameters][mk-param]. It can also catch [inactive lifecycle nodes][mk-lifecycle] that you name.
- **ROS Graph Debugger** shows the live graph in a browser, with rates and [CPU load][rgd-features], and callback times if you give it a trace. It can also analyse [an existing rosbag][rgd-bag] and [fail a CI job][rgd-assert].
- **RobotOps** goes on to the repair: it proposes one, asks a person, and [measures the robot again][ro-verify]. It also checks [laser scans for frozen data][ro-sensor], and [parameters and lifecycle states][ro-params].

### What they lack

- **`ros2 doctor`** takes [no manifest][doc-command], so it can't tell a fault from an unused topic. It names [no root cause][doc-checks], so it isn't in the [results](#results).
- **ros2_medkit**'s watchdog is a plugin that must be [built from source][mk-install] and [loaded][mk-load]. A node that never started is [never reported dead][mk-dead].
- **ROS Graph Debugger** lists [most issues separately][rgd-analysis], without saying which one caused the others. It says itself that a low rate [doesn't prove a slow node][rgd-bottleneck]. It doesn't measure [images and point clouds][rgd-probe] unless told to.
- **RobotOps** can only blame [components in its manifest][ro-diag], which is that of [its own demo robot][ro-manifest], though a script can [learn one from a running robot][ro-limits]. It has [no diagnosis without an LLM][ro-model], and [no licence][ro-licence].

### Not verified

- **How well the other three detect faults.** We read their code but didn't run them. We ran only `ros2 doctor`, on the demo pipeline: it found a QoS mismatch in 5 of 5 runs with the ROS daemon already up, but missed it in the one run without. With a wrong remap, it warned of both one-sided topics in only 1 of 6.
- **RobotOps' own result:** it reports the [right component in 15 of 15 runs][ro-results]. Every run had a fault, so this says nothing about false alarms.
- **Whether an LLM diagnoses well through MCP.** ROS Graph Debugger says that it [hasn't measured this][rgd-eval], and we found no figures for ros2_medkit.
- **ros2_medkit's hosted platform**, which [advertises root causes][mk-platform]. We didn't try it.

[doc-checks]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/setup.py#L7-L49
[doc-command]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/ros2doctor/command/doctor.py#L22-L45
[doc-qos]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/ros2doctor/api/qos_compatibility.py#L28-L99
[doc-readme]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/README.md
[doc-topic]: https://github.com/ros2/ros2cli/blob/cd05e736a9cb1818c965b38892e25619509974c0/ros2doctor/ros2doctor/api/topic.py#L33-L47
[mk-codes]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L1918-L1921
[mk-commit]: https://github.com/selfpatch/ros2_medkit/commit/48a7d25e540b28a3fbf45d5624c64b9a48998a82
[mk-corr]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/docs/tutorials/fault-correlation.rst
[mk-dead]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L115
[mk-features]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/README.md?plain=1#L156
[mk-install]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/docs/installation.rst?plain=1#L54-L58
[mk-lifecycle]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L675
[mk-load]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L29
[mk-mcp]: https://github.com/selfpatch/ros2_medkit_mcp
[mk-orphan]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L137-L164
[mk-param]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L477
[mk-platform]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/README.md?plain=1#L180
[mk-qos]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_watchdog/README.md?plain=1#L247-L269
[mk-rate]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/src/ros2_medkit_plugins/ros2_medkit_graph_provider/README.md
[mk-readme]: https://github.com/selfpatch/ros2_medkit/blob/48a7d25e540b28a3fbf45d5624c64b9a48998a82/README.md
[rgd-analysis]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py
[rgd-assert]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md#ci-health-gate-no-baseline-needed
[rgd-bag]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md#from-a-bag-offline-no-live-system
[rgd-bottleneck]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py#L313-L363
[rgd-changelog]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/CHANGELOG.md?plain=1#L90
[rgd-commit]: https://github.com/rsasaki0109/ros_graph_debugger/commit/1994d33b5baae6631aab8cc4384406ec9df81fbb
[rgd-eval]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/docs/investigation-cases.md?plain=1#L154
[rgd-features]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md#features
[rgd-mcp]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md#ai-friendly-by-design
[rgd-probe]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md#safety-probing-is-opt-in-and-bounded
[rgd-qos]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py#L65-L83
[rgd-rate]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py#L102-L119
[rgd-readme]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/README.md
[rgd-tf]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py#L167-L181
[rgd-topic]: https://github.com/rsasaki0109/ros_graph_debugger/blob/1994d33b5baae6631aab8cc4384406ec9df81fbb/ros_graph_debugger/analysis.py#L40-L63
[ro-commit]: https://github.com/Greninja44/robotops/commit/260797f93f311d33b4eac63d0cfbdd92d4098508
[ro-diag]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/agent/diagnosis.py#L78-L135
[ro-licence]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md#license
[ro-limits]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md#limitations
[ro-manifest]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/common.py#L14
[ro-model]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md#evidence-grounded-agent-design
[ro-nodes]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/nodes.py#L10-L56
[ro-params]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/nodes.py#L59-L102
[ro-qos]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/topics.py#L67-L77
[ro-rate]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/topics.py#L94-L115
[ro-results]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/benchmarks/results_20260920_052452.md
[ro-sensor]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/topics.py#L118-L155
[ro-tf]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/backend/ros_tools/tf.py#L9-L33
[ro-verify]: https://github.com/Greninja44/robotops/blob/260797f93f311d33b4eac63d0cfbdd92d4098508/README.md#safety-model
