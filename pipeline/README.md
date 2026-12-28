# Demo pipeline

A simulated arm that keeps completing pick-and-place cycles:

```mermaid
flowchart LR
  C["/camera_driver"] -- "/camera/image" --> D["/object_detector"]
  D -- "/detections" --> P["/grasp_planner"]
  P -- "/grasp_pose" --> A["/arm_controller"]
  A -- "/joint_states" --> R["/robot_state_publisher"]
  D -- "/tf: object" --> P
  R -- "/tf: arm, /tf_static: camera" --> P
```

| Node | Package | Does |
|---|---|---|
| `/camera_driver` (C++) | `demo_pipeline` | Publishes `/camera/image` at 30 Hz: a red square that jumps to a new table position every 4 s |
| `/object_detector` (Python) | `demo_perception` | Finds the square. Publishes `/detections` and the frame `camera_optical_frame → object`, both with the image's timestamp |
| `/grasp_planner` (C++) | `demo_pipeline` | Publishes a target on `/grasp_pose` for every detection, or nothing if the object's or the hand's transform is over 0.5 s old |
| `/arm_controller` (C++) | `demo_pipeline` | Loops through fixed poses, turning the base joint towards the latest target. Publishes `/joint_states` at 50 Hz and `/cycle_count` after each cycle, about every 10 s. With no target for 1 s, it finishes the cycle and holds its home pose |
| `/robot_state_publisher` | stock | Publishes the Panda's frames and the fixed camera frame, from [`panda_with_camera.urdf.xacro`](demo_pipeline/urdf/panda_with_camera.urdf.xacro) |

There is no inverse kinematics and no real grasping.

[`manifest.yaml`](manifest.yaml) describes the healthy system.

## Run it

From the repo root. No GPU or display is needed.

```sh
docker build -t demo-pipeline pipeline
docker run --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline
```

`--network none` stops it from discovering ROS nodes in other containers. `--ipc shareable` lets another container join its shared memory, which Fast DDS uses to carry messages.

Look at it from a second terminal with any ROS tool:

```sh
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 topic hz /camera/image
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 topic echo /cycle_count
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 run tf2_ros tf2_echo panda_link0 object
```

## Launch options

Every node has a `<node>_args` option, such as `camera_driver_args`, that passes ordinary ROS arguments to it. Add one of these after the image name in `docker run`:

```sh
# Frame rate. Write it as a decimal: ROS rejects an integer for this parameter.
ros2 launch demo_pipeline pipeline.launch.py camera_driver_args:="-p frame_rate:=15.0"

# Joint states per second, also a decimal
ros2 launch demo_pipeline pipeline.launch.py arm_controller_args:="-p publish_rate:=20.0"

# Remap a topic
ros2 launch demo_pipeline pipeline.launch.py object_detector_args:="-r /camera/image:=/other/image"

# Override a subscriber's QoS
ros2 launch demo_pipeline pipeline.launch.py object_detector_args:="-p qos_overrides./camera/image.subscription.reliability:=reliable -p qos_overrides./camera/image.subscription.durability:=transient_local"
```

Check the result with `ros2 param get`, `ros2 node info` or `ros2 topic info -v`. Nothing is restarted if a node exits.

## Test it

The tests start real containers from the `demo-pipeline` image, so build it first.

```sh
pip install -r pipeline/tests/requirements.txt
pytest pipeline/tests
```

The healthy check alone compares a running pipeline with every limit in the manifest, and checks that `/cycle_count` keeps rising:

```sh
pytest pipeline/tests -k "manifest or cycle_count"
```
