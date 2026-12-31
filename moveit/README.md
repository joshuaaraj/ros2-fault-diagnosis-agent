# MoveIt 2 demo

The tool's rules, tried on a system that this project didn't write: [MoveIt's own Panda demo](https://github.com/moveit/moveit_resources/tree/ros2/panda_moveit_config) with mock hardware. This is an example, not part of the benchmark: each case was recorded once, so it says nothing about how often the tool is right.

- [`headless.launch.py`](launch/headless.launch.py) starts the stock launch file without RViz, and adds an option to remap a topic. Nothing else is changed.
- [`manifest.yaml`](manifest.yaml) was written by hand, from a healthy run.
- [`tool/Dockerfile`](tool/Dockerfile) adds the message types that the demo uses to the tool's image. The tool itself is unchanged.

## Run it

From the repo root. No GPU or display is needed.

```sh
docker build -t fault-diagnosis tool
docker build -t fault-diagnosis-moveit moveit/tool
docker build -t moveit-demo moveit
docker run --rm --init --name moveit-demo --network none --ipc shareable moveit-demo
```

It is ready after about 10 s, when it prints `Configured and activated panda_hand_controller`. Then diagnose it from a second terminal:

```sh
mkdir -p runs
docker run --rm --init --network container:moveit-demo --ipc container:moveit-demo \
  -v "$PWD/moveit/manifest.yaml:/work/manifest.yaml:ro" -v "$PWD/runs:/work/runs" \
  fault-diagnosis-moveit run --manifest manifest.yaml
```

**Dead node:** kill a node, wait about 20 s for it to leave the ROS graph, and diagnose again. Nothing restarts it.

```sh
docker exec moveit-demo pkill -9 -f lib/robot_state_publisher
```

**Wrong remap:** stop the demo, and start it so that `/robot_state_publisher` listens to the wrong topic. Then diagnose it again.

```sh
docker run --rm --init --name moveit-demo --network none --ipc shareable moveit-demo \
  ros2 launch /moveit/headless.launch.py remap:=robot_state_publisher:/joint_states:=/robot/joint_states
```

## What the tool said

| Case | Report | Right? |
|---|---|---|
| No fault | [No fault found](reports/healthy.txt) | Yes |
| Wrong remap | [`/robot_state_publisher` has a wrong remap of `/joint_states`](reports/wrong-remap.txt) (suspected) | Yes |
| `robot_state_publisher` killed | [`/robot_state_publisher` is a dead node](reports/dead-node.txt) | Yes |
| `ros2_control_node` killed | [Four dead nodes](reports/dead-process.txt) | Partly: all four are dead, but from one cause |
| No fault, and no manifest | [Seven suspected dead nodes](reports/healthy-no-manifest.txt) | No |

The JSON report of each case is beside it. Each case ran in a container of its own.

## What it can't handle

The rules were frozen for the benchmark before this was tried, so these were left as they are:

- **Several nodes in one process:** `ros2_control_node` runs the controller manager and every controller. If it dies, the tool names a dead node for each one in the manifest, as it doesn't know which nodes share a process. To see it, kill it with `docker exec moveit-demo pkill -9 ros2_control`.
- **Names that change at every start**, such as `/move_group_private_94057512935840`: a manifest has no wildcards, so it can't list them. If only that part of MoveIt fails, or loses `/joint_states`, the tool doesn't notice.
- **Nodes that only log**, such as `/move_group/moveit`, never answer a parameter call, even in a healthy system. This isn't counted as a fault, as nothing expects them to publish.
- **Optional inputs, without a manifest:** MoveIt and its controllers subscribe to topics such as `/collision_object` that nobody has to publish. The tool suspects a missing publisher for each, even in a healthy system. With the manifest, it doesn't.

## Cost of probing every topic

Low enough that the tool needs no option to probe only the manifest's topics. CPU is in percent of one core, during the window only:

| | No recorder | Manifest's topics only | Every topic |
|---|---|---|---|
| Topics listened to | – | 7 | 40 |
| Topics with messages | – | 4 | 11 |
| Messages per second | – | 119 | 739 |
| The demo's CPU | 7.0% | 7.2% | 7.9% |
| The recorder's CPU | – | 5.3% | 8.0% |
| The recorder's memory | – | 79 MB | 104 MB |
| Size of the recording | – | 0.5 MB | 1.1 MB |
| Messages missed | – | 0 | 0 |

- **How:** the mean of 3 windows of 10 s for each column, in three demos at the same time. The computer has 16 cores and was also running other work. The demo's CPU varied by up to 1.3 points between windows of the same column, so its differences are rough.
- **Messages missed** are gaps between the first and last message of a topic with a single publisher. `/joint_states` kept its 100 Hz in both columns.
- **Not covered:** the arm stood still, so MoveIt sent nothing about planning or moving. There are also no camera images or point clouds, which would cost more.

[`probe-cost.json`](reports/probe-cost.json) has every window. To repeat it, which takes about a minute:

```sh
python3 moveit/measure_probe.py
```

## Test it

The tests start the first three cases above in real containers, so build the images first. CI doesn't run them.

```sh
pip install -r pipeline/tests/requirements.txt
pytest moveit/tests
```
