# ROS 2 fault diagnosis

**A read-only ROS 2 fault-diagnosis tool that measures whether its LLM beats its own rules.**

Your robot stopped, and nothing says why. Give this tool a description of the intended system, and it names the root cause and shows its evidence. It knows five common ROS 2 Jazzy faults: a dead node, a QoS mismatch, a wrong remap, a slow publisher and stale TF.

> **No detectable difference: the LLM fixed none of the scenarios the rules got wrong.**
>
> Rules reviewed by a local LLM, against the rules alone, on 18 faulty scenarios: 0 wins, 1 loss, p = 1.000. [Results](#results)

<!-- The 60-second video goes here (#83). -->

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
- **Not the limit of rules in general.** These rules deliberately get only four measurements: rates, QoS, nodes and frame ages. So their failures on H1, H2 and H7 don't show that no rule could solve them. We expected them to fail H8 too, but they solved it.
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
- [`GLOSSARY.md`](GLOSSARY.md): what the terms mean.
