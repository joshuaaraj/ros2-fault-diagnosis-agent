# Demo pipeline

| Node | Package | Does |
|---|---|---|
| `/camera_driver` (C++) | `demo_pipeline` | Publishes `/camera/image` at 30 Hz: a red square that jumps to a new table position every 4 s |
| `/object_detector` (Python) | `demo_perception` | Finds the square. Publishes `/detections` and the frame `camera_optical_frame → object`, both with the image's timestamp |

[`manifest.yaml`](manifest.yaml) describes the healthy system.

## Run it

From the repo root. No GPU is needed.

```sh
docker build -t demo-pipeline pipeline
docker run --rm --init --name demo-pipeline --network none --ipc shareable demo-pipeline
```

`--network none` stops it from discovering ROS nodes in other containers. `--ipc shareable` lets another container join its shared memory, which Fast DDS uses to carry messages.

Look at it from a second terminal with any ROS tool:

```sh
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 topic hz /camera/image
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 topic hz /detections
docker exec -it demo-pipeline /ros_entrypoint.sh ros2 run tf2_ros tf2_echo camera_optical_frame object
```

## Launch options

`camera_driver_args` and `object_detector_args` pass ordinary ROS arguments to that node. Add one of these after the image name in `docker run`:

```sh
# Frame rate. Write it as a decimal: ROS rejects an integer for this parameter.
ros2 launch demo_pipeline pipeline.launch.py camera_driver_args:="-p frame_rate:=15.0"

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
