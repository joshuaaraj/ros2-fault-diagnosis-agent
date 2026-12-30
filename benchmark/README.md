# Benchmark

Scores the tool on 22 scenarios. So far it runs single trials. Some use [faulty executables](#faulty-executables), because `pipeline/` has no fault-specific switches of its own.

**This folder contains the benchmark's answers. No diagnoser may be able to read it.** The scenarios and scoring rules are in [`docs/benchmark/`](../docs/benchmark/).

## Run one trial

Needs Docker and Python 3.10 or newer. From the repo root:

```sh
docker build -t demo-pipeline pipeline
docker build -t fault-diagnosis tool
pip install -r benchmark/requirements.txt
python benchmark/run_trial.py B5
```

It takes about two minutes, and prints the score of the rules:

```text
B5 trial 1, rules-only: correct
  Answer: diagnosed, dead_node at /camera_driver
  Truth:  fault, dead_node at /camera_driver
```

1. **Healthy launch:** a fresh pipeline must meet every limit in the manifest, and `/cycle_count` must rise. These are two of the [pipeline's own tests](../pipeline/README.md#test-it).
2. **Scenario launch:** a second fresh pipeline gets the scenario's change, if it has one. The change is there from the launch, except for a kill or a hang. 30 s after that, or else after all nodes are up, it is recorded for 15 s and then stopped.
3. **Check:** the recording must show the injected change, and every process that wasn't killed must still run. Symptoms are never checked, because dropping trials with unusual ones would select convenient trials. So a healthy scenario that dips below a limit is kept.
4. **Diagnosis:** the diagnoser's container has no network, and sees only copies of the manifest and the recording, and an output folder.

If the launch or the check fails, the trial is discarded, the reason is logged, and it starts again from step 1. After three failures the scenario is reported as broken. It isn't added to `excluded_scenarios`: that is a decision for a person.

Everything is saved in `runs/benchmark/`, or the folder given by `--out`:

```text
trials.json                     # the trial log: the only file that links a recording to its scenario
recordings/<random id>.json
diagnoses/<random id>/          # the reports
```

Running a scenario again with the same folder adds its next trial, up to `trials_per_scenario`. If the last diagnosis failed, it is repeated on the same recording instead. Don't run two at once with the same folder.

`--no-diagnosis` stops after the check, to test an injection. The hard scenarios can only be run this way: no diagnoser may run on them before the freeze. What it records counts as a trial, so give such tests their own `--out` folder.

The exit code is 0 if a trial was scored, right or wrong, or recorded with `--no-diagnosis`, 1 if the scenario is broken, 2 for an error such as a missing image, and 130 after Ctrl+C. `PIPELINE_IMAGE` and `TOOL_IMAGE` can name other images.

## Score saved reports

Needs Python 3.10 or newer, but no ROS, model or network:

```sh
pip install -r benchmark/requirements.txt
python benchmark/score.py --trials trials.json --local runs/local \
  --reference runs/reference --no-manifest runs/no-manifest > results.md
```

It prints the result sentence and every table as Markdown. `--reference` and `--no-manifest` are optional. If the local run has missing trials or scenarios that weren't declared as excluded, it lists them and gives no result sentence.

The exit code is 0 if the reports were scored, even if some are missing, and 2 if an input can't be used.

### What it reads

- **Reports:** every `report.json` anywhere under each folder. One folder per run, because a hybrid report that never called the LLM doesn't say which model it had.
- **The trial log**, written by the harness:

  ```json
  {
    "trials_per_scenario": 5,
    "recordings": [{"id": "...", "sha256": "...", "scenario": "B1", "trial": 1}],
    "excluded_scenarios": [{"scenario": "H5", "reason": "..."}],
    "discarded_trials": [{"scenario": "B1", "reason": "..."}],
    "setup_reruns": [{"run": "local", "variant": "hybrid"}]
  }
  ```

  `id` is the name of the recording's file, and the scorer ignores it. `trials_per_scenario` is 5 or 3. A scenario that was cut or broke after the freeze goes in `excluded_scenarios`: it is left out for every variant, and doesn't count as missing. Trial 1 is the scenario's first valid recording, the only one used by the other two runs. `run` is `local`, `reference` or `no-manifest`.

From a report it uses `variant` (`rules-only`, `hybrid` or `LLM-only`), `recording.sha256`, `manifest` (null without one) and, in `answer`, `outcome`, `root_causes` and `fallback_reason`. If `llm` isn't null, it also needs `time_s`, `tokens` and `tool_calls`, and `dollars` in the reference run. The tool doesn't write these four yet.

Each root cause has one node as its `location`. A QoS mismatch may instead have a list of both endpoints' nodes, in either order, which is right only without a manifest.

## Scenario files

`scenarios/<ID>.yaml` holds the group, the true root causes and the predictions. `also_accept` lists other names for the same node. `other_endpoint` is the far side of a QoS mismatch, accepted only without a manifest. The scorer ignores any other field.

Each also has:

- `injection`: what is changed, empty if nothing is.
  - `ros_arguments`: ordinary ROS arguments by executable, passed through the pipeline's [launch options](../pipeline/README.md#launch-options).
  - `rename`: another node name for an executable.
  - `extra_node`: a script in [`nodes/`](nodes/) that runs beside the pipeline. Its node and process have the script's name.
  - `kill`: a process that gets a SIGKILL once all nodes are up.
  - `faulty_executable`: one of the [faulty executables](#faulty-executables), as `<executable>/<fault>`.
  - `wait_for_file`: a file in the pipeline's container that appears when the fault begins. The 30 s start then.
- `recording_check`: a list of what the recording must show, empty if nothing is changed. It names the injected change, never a symptom. [`checks.py`](harness/checks.py) has every kind of check. Each must fail on a healthy recording.

## Faulty executables

Each source file in [`faulty/`](faulty/) derives from a normal node class and overrides one method. It has no parameters, log messages or node name of its own.

| Executable | Fault | Scenarios |
|---|---|---|
| `camera_driver/late_stamps` | Stamps images 2 s late | H2 |
| `camera_driver/hangs` | Blocks forever after 10 s, but stays listed | H8 |
| `arm_controller/late_stamps` | Stamps joint states 2 s late | H1 |
| `object_detector/late_transforms` | Stamps the object's transform 2 s late, but not the detections | B9, H4 |
| `object_detector/skips_frames` | Uses every third image: 5 Hz from a 15 Hz camera | H3 |

`run_trial.py` builds the pipeline's image with the normal executable replaced. To build one by hand:

```sh
docker build -t faulty-pipeline --build-arg FAULTY=camera_driver/hangs benchmark/faulty
```

## Test it

```sh
pytest benchmark/tests        # without Docker
pytest benchmark/live_tests   # real trials of B5 and H8; needs both images
```
