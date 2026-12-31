# Benchmark

Scores the tool on 22 scenarios, in [single trials](#run-one-trial) or [all at once](#run-the-whole-benchmark). Some use [faulty executables](#faulty-executables), because `pipeline/` has no fault-specific switches of its own.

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

## Run the whole benchmark

`run_all.py` makes every recording and diagnosis, and scores them. It needs what a single trial needs, and on this machine:

- [Ollama](https://ollama.com) with `qwen3.5:9b`, at its default address
- `ANTHROPIC_API_KEY`, for the reference model. **This costs money and sends the recordings to Anthropic.** `--skip reference` leaves it out.

Build both images first, as above. Then, for a small free run of about 15 minutes:

```sh
python benchmark/run_all.py --out runs/small --scenarios B5 B7 N1 --trials 2 --skip reference
```

The full run takes hours, and needs the [freeze](../docs/benchmark/scoring.md#before-the-freeze):

```sh
python benchmark/run_all.py --pilot    # a few paid diagnoses, and what the full run would cost
python benchmark/run_all.py --frozen
```

- **Local run:** the trials are shuffled. Each is recorded as [above](#run-one-trial), and all three variants then diagnose it in a shuffled order.
- **Reference model and no manifest:** these follow, on each scenario's trial 1. The reference model does the hybrid first, and LLM-only on base scenarios last, so that running out of budget costs the least important ones.
- **LLM variants** run in the same kind of container as the rules, except that it can reach the network, for the model.

### Stop and go on

Stop it at any time, and give the same command again to go on. Finished recordings and diagnoses are kept and never repeated; only what was cut short starts again. Containers left by a killed run are removed first.

It refuses to go on if the settings or versions have changed: the images, the benchmark's code, the manifest, the prompts, or the local model and Ollama. A change of the images, code or manifest also stops a run on its way. So don't update Ollama, rebuild the images or edit `benchmark/` in the meantime. The tool's image must match the code in `tool/`.

### Settings

They can't be changed once a run has started, so make the [cuts](../docs/benchmark/scoring.md#trials) before.

| Option | Effect |
|---|---|
| `--trials 3` | 3 trials per scenario instead of 5. 1 or 2 are for testing: they give no result sentence |
| `--exclude H5="out of time"` | Cuts a scenario and declares why. Can be repeated |
| `--scenarios B1 N1` | Runs only these. The scorer lists the others as missing |
| `--skip no-manifest reference` | Leaves out one or both of these runs |
| `--effort medium`, `--reference-model claude-sonnet-5-6` | A cheaper reference model |
| `--cut-llm-only base hard` | No LLM-only with the reference model on these scenarios |
| `--frozen` | Confirms the freeze. Without it, hard scenarios are refused |
| `--out`, `--spending` | Where to save the run, and the spending |

### When something fails

- **A model server fails:** the diagnosis is rerun on the same recording and seed, after 10 s and then 60 s. The third failure counts as the diagnoser's own, and only then does the hybrid's fallback count. After three such diagnoses in a row, the run stops, so that an outage doesn't ruin the rest: repair the server, then go on.
- **A scenario is broken:** the others go on. Going on with the run tries it again. To leave it out for good, add it to `excluded_scenarios` in `trials.json`.
- **Docker or the tool fails:** the run stops, as a retry is no help.

### Spending

All pilots and runs share a budget of $20, counted in `runs/spending.json` in this repo. Keep that file, and use only one: another worktree or clone doesn't know it.

- One diagnosis may cost $2 at most. With less than that left, no more are started, so that all have the same limit.
- An interrupted diagnosis counts with all that it was allowed to cost, because its real cost is unknown.
- A diagnosis that hits its cap is scored as the diagnoser's own failure, like any other [limit](../docs/benchmark/scoring.md#runs-that-fail).

The pilot diagnoses B1, B7 and B9 with both LLM variants, in `runs/pilot`, and projects the cost from the mean of each variant. Its recordings are never scored. Give it `--exclude` or `--cut-llm-only` to see what a cut would save, without paying again. Another model or effort needs another `--out`.

### What it saves

```text
plan.json          # settings, versions, commit, and every diagnosis with its order and seed
trials.json        # the trial log
recordings/
local/<recording id>/<variant>/<report id>/report.json
reference/         # the same
no-manifest/       # the same
unscored/          # failed attempts that were rerun
results.md         # the scores
unfinished/, lock  # only for the command itself
```

The exit code is 0 if every diagnosis was made, 1 if some are missing, which it then lists, 2 for an error, and 130 after Ctrl+C.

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
    "setup_reruns": [{"run": "local", "variant": "hybrid", "recording": "...", "reason": "..."}]
  }
  ```

  `id` is the name of the recording's file. The scorer ignores it, and the `recording` and `reason` of a rerun. `trials_per_scenario` is 5 or 3. A scenario that was cut or broke after the freeze goes in `excluded_scenarios`: it is left out for every variant, and doesn't count as missing. Trial 1 is the scenario's first valid recording, the only one used by the other two runs. `run` is `local`, `reference` or `no-manifest`.

From a report it uses `variant` (`rules-only`, `hybrid` or `LLM-only`), `recording.sha256`, `manifest` (null without one) and, in `answer`, `outcome`, `root_causes` and `fallback_reason`. If `llm` isn't null, it also needs `time_s`, `tokens` and `tool_calls`, and `dollars` in the reference run.

Each root cause has one node as its `location`. A QoS mismatch may instead have a list of both endpoints' nodes, in either order, which is right only without a manifest. Also only without one, a dead node may have a null `location`, if the tool knows just the topic that lacks a publisher. That names no node, so it is never right.

## Compare recordings

Finds leaks: what sets each scenario's recordings apart from healthy ones. It needs trials of N1 and of the scenarios, made with `--no-diagnosis`, and no diagnoser runs:

```sh
python benchmark/compare_recordings.py runs/tuning/* runs/injection-check/*
```

For each scenario, it lists the nodes and whether they answer, publishers, subscribers, types, QoS, parameters, frames, log texts, silent topics and changes during the window that no healthy recording has, or that all of them have and this one lacks. Whether each is a natural result of the fault is for a person to judge. Rates and ages are left out, as those are what the tool measures. It also searches all of the text in every recording for words such as "fault" and "inject", and for scenario IDs.

The last results are in [`pre-freeze.md`](../docs/benchmark/pre-freeze.md).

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

`run_trial.py` and `run_all.py` build the pipeline's image with the normal executable replaced. To build one by hand:

```sh
docker build -t faulty-pipeline --build-arg FAULTY=camera_driver/hangs benchmark/faulty
```

## Test it

```sh
pytest benchmark/tests        # without Docker
pytest benchmark/live_tests   # with Docker and both images: real trials of B5 and H8, no LLM
```
