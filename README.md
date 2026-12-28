# ROS 2 fault-diagnosis agent

A tool that inspects a running ROS 2 Jazzy system, names the root cause of a failure, and shows its evidence. It is being built; so far only the first two nodes of the demo pipeline exist.

The repo has three separate parts:

- [`tool/`](tool/README.md): records and diagnoses a running system. Never depends on the benchmark.
- [`pipeline/`](pipeline/README.md): the demo system that the tool is tried on.
- [`benchmark/`](benchmark/README.md): injects faults into the pipeline and scores the tool.

To start the pipeline, you need only Docker:

```sh
docker build -t demo-pipeline pipeline
docker run --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline
```

Terms are defined in [`GLOSSARY.md`](GLOSSARY.md).
