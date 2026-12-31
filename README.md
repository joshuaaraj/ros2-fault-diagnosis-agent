# ROS 2 fault-diagnosis agent

A tool that inspects a running ROS 2 Jazzy system, names the root cause of a failure, and shows its evidence. It is being built; so far it can name a dead node, a QoS mismatch, a wrong remap, a slow publisher and stale TF in the demo pipeline. Rules do this by default; a [local LLM](tool/README.md#diagnose-with-a-local-llm) can do it instead, or [review their answer](tool/README.md#let-a-local-llm-review-the-rules). Both can also use [Claude](tool/README.md#use-claude-instead-of-a-local-model), a hosted model.

The repo has four separate parts:

- [`tool/`](tool/README.md): records and diagnoses a running system. Never depends on the benchmark.
- [`pipeline/`](pipeline/README.md): the demo system that the tool is tried on.
- [`benchmark/`](benchmark/README.md): injects faults into the pipeline and scores the tool.
- [`moveit/`](moveit/README.md): tries the tool on MoveIt 2's own demo, a system that this project didn't write.

To start the pipeline, you need only Docker:

```sh
docker build -t demo-pipeline pipeline
docker run --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline
```

To diagnose it, see [`tool/`](tool/README.md#run-it).

Terms are defined in [`GLOSSARY.md`](GLOSSARY.md).
