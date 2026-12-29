# Benchmark

Scores the tool on 22 scenarios. So far it has the scenario files and the scorer; the harness and the faulty executables come later. The faulty executables derive from the node classes in `pipeline/`, which has no fault-specific switches of its own.

**This folder contains the benchmark's answers. No diagnoser may be able to read it.** The scenarios and scoring rules are in [`docs/benchmark/`](../docs/benchmark/).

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
    "recordings": [{"sha256": "...", "scenario": "B1", "trial": 1}],
    "excluded_scenarios": [{"scenario": "H5", "reason": "..."}],
    "discarded_trials": [{"scenario": "B1", "reason": "..."}],
    "setup_reruns": [{"run": "local", "variant": "hybrid"}]
  }
  ```

  `trials_per_scenario` is 5 or 3. A scenario that was cut or broke after the freeze goes in `excluded_scenarios`: it is left out for every variant, and doesn't count as missing. Trial 1 is the scenario's first valid recording, the only one used by the other two runs. `run` is `local`, `reference` or `no-manifest`.

From a report it uses `variant` (`rules-only`, `hybrid` or `LLM-only`), `recording.sha256`, `manifest` (null without one) and, in `answer`, `outcome`, `root_causes` and `fallback_reason`. If `llm` isn't null, it also needs `time_s`, `tokens` and `tool_calls`, and `dollars` in the reference run. The tool doesn't write these four yet.

Each root cause has one node as its `location`. A QoS mismatch may instead have a list of both endpoints' nodes, in either order, which is right only without a manifest.

## Scenario files

`scenarios/<ID>.yaml` holds the group, the true root causes and the predictions. `also_accept` lists other names for the same node. `other_endpoint` is the far side of a QoS mismatch, accepted only without a manifest. The scorer ignores any other field.

## Test it

```sh
pytest benchmark/tests
```
