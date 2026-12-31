# Benchmark v1: results and data

The scored run of 2026-12-30 and 31, made from the tag [`benchmark-v1`](https://github.com/joshuaaraj/ros2-fault-diagnosis-agent/tree/benchmark-v1). **These files contain the answers. No diagnoser may be able to read them.**

| File | What it holds |
|---|---|
| [`results.md`](results.md) | The scorer's output: the result sentence, and every table with the predictions beside it |
| [`trials.json`](trials.json) | Which recording belongs to which scenario and trial, and discarded trials |
| [`plan.json`](plan.json) | The settings, versions, seeds and order of the 372 diagnoses |
| [`data.tar.xz`](data.tar.xz) | All 110 recordings, 372 reports and 222 transcripts, 80 MB unpacked |

- **Nothing was discarded, rerun or excluded**, and nothing was changed after the freeze.
- **Spending:** $0. The [reference model was left out](../scoring.md#the-reference-model) before the freeze.
- **One edit:** in `plan.json`, the path of the spending file was shortened to leave out a user name. The data was searched for user names, host names, IP and email addresses, keys and home folders, and has none.

## Score it again

It needs no ROS, model or network. From the repo's root:

```sh
pip install -r benchmark/requirements.txt
mkdir -p runs/published && tar -xJf docs/benchmark/results/data.tar.xz -C runs/published
python benchmark/score.py --trials docs/benchmark/results/trials.json \
  --local runs/published/local --no-manifest runs/published/no-manifest > runs/published/results.md
diff runs/published/results.md docs/benchmark/results/results.md
```

A report is in `local/<recording id>/<variant>/<report id>/report.json`, or under `no-manifest/`. An LLM's transcript is beside it.
