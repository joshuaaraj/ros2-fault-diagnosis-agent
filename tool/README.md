# Tool

Watches a running ROS 2 system for one window, then says what is wrong and shows its evidence. So far it knows three faults: a dead node, a QoS mismatch and a wrong remap.

## Run it

From the repo root, with the [demo pipeline](../pipeline/README.md) running:

```sh
docker build -t fault-diagnosis tool
mkdir -p runs
docker run --rm --init --network container:demo-pipeline --ipc container:demo-pipeline \
  -v "$PWD/pipeline/manifest.yaml:/work/manifest.yaml:ro" -v "$PWD/runs:/work/runs" \
  fault-diagnosis run --manifest manifest.yaml
```

It waits 3 to 10 s for discovery, observes for 15 s (`--window` changes this), prints the report and saves:

```text
runs/recordings/<id>.json              # everything it observed
runs/diagnoses/<id>/report.json        # the diagnosis; the printed report shows nothing else
```

To see it find a fault, kill the camera, wait about 20 s for it to leave the ROS graph, and run the same command again:

```sh
docker exec demo-pipeline pkill -9 camera_driver
```

The pipeline's [launch options](../pipeline/README.md#launch-options) can give its nodes wrong QoS or a wrong topic name.

If the system uses a `ROS_DOMAIN_ID`, pass the same one with `-e ROS_DOMAIN_ID=...`.

The exit code is 0 when a diagnosis was made, whatever it found, 2 for an error such as a bad manifest, and 130 after Ctrl+C.

The report also lists nodes and topics that the manifest leaves out, and topic types that differ from it; they are never faults. It skips `/rosout` and `/parameter_events`, which every node has, and `/tf` and `/tf_static` if the manifest has frames.

## Record and diagnose separately

`record` takes the place of `run --manifest manifest.yaml` above and only saves the recording. `diagnose` needs Python 3.10 or newer, but not ROS or Docker:

```sh
pip install ./tool
fault-diagnosis diagnose runs/recordings/<id>.json --manifest pipeline/manifest.yaml
```

## Manifest

The [demo pipeline's manifest](../pipeline/manifest.yaml) shows the format. Every field is optional, and what is left out isn't checked. Names are fully qualified and match exactly, without wildcards. A frame may also have `static: true`, and then no `max_age_s`.

A topic's `reliability` and `durability` are what its publishers offer. A subscriber may ask for less, as `/robot_state_publisher` does on `/joint_states`.

If `nodes` is given, every publisher and subscriber must be in it; one that isn't is treated as a contradiction, since it is usually a typo.

**Checked so far:** that each node runs, that it has its publishers and subscribers, and that publishers and subscribers have compatible QoS. Rates and frames are read but not checked yet, so "No fault found" says nothing about them.

## What it can and can't blame

- **QoS mismatch:** ROS itself judges every pair, on every topic, and the recording stores its result. The manifest's `reliability` and `durability` only decide which side is wrong. If they are left out, or one side is a node that isn't in the manifest, the pair is reported as unexplained and nobody is blamed. A compatible difference from the manifest is not a fault.
- **Wrong remap of a topic:** a node lacks an intended topic and uses one that isn't intended for it. This is confirmed if it is the only such topic of the intended `type`, and suspected if there are several, if the manifest gives no `type`, or if it is a second endpoint on a topic the node should use anyway. If fewer topics are found than are missing, nothing is blamed.
- **Node under a wrong name:** recognised only if the node took the name of another node in the manifest, and has an endpoint that the other shouldn't have. A node running under an unlisted name is reported as a dead node, with the unlisted name in the notes.

Recordings made before QoS pairs were stored (format 1) can't be diagnosed; record again.

## Layout

`recorder.py` is the only module that needs ROS. It is read-only, as [`GLOSSARY.md`](../GLOSSARY.md) defines it. The rest reads only a recording and a manifest.

The tool never imports from `benchmark/`, and its image doesn't contain it.

## Test it

```sh
pip install './tool[test]'
pytest tool/tests                # the core; no ROS or Docker
pytest -n 4 tool/live_tests      # real containers; build both images first
```
