# Differences from healthy recordings

Printed by `benchmark/compare_recordings.py` on 2026-12-30. **This file contains the answers. No diagnoser may be able to read it.**

Compared with 10 recordings of N1.

## B1

3 recordings.

- new: /cycle_count is silent
- new: /detections is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No detections received for # s
- new: log object_detector [30] No image received for # s
- new: parameter /object_detector qos_overrides./camera/image.subscription.reliability = reliable (reliability for subscription `/camera/image` with id `None`)
- new: subscriber /object_detector on /camera/image (sensor_msgs/msg/Image), reliability reliable, durability volatile
- gone: /cycle_count is heard
- gone: /detections is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent
- gone: frame object in camera_optical_frame on /tf
- gone: parameter /object_detector qos_overrides./camera/image.subscription.reliability = best_effort (reliability for subscription `/camera/image` with id `None`)
- gone: subscriber /object_detector on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile

## B2

3 recordings.

- new: /cycle_count is silent
- new: parameter /arm_controller qos_overrides./grasp_pose.subscription.durability = transient_local (qos policy {durability} for subscription {/grasp_pose})
- new: subscriber /arm_controller on /grasp_pose (geometry_msgs/msg/PoseStamped), reliability reliable, durability transient_local
- gone: /cycle_count is heard
- gone: parameter /arm_controller qos_overrides./grasp_pose.subscription.durability = volatile (qos policy {durability} for subscription {/grasp_pose})
- gone: subscriber /arm_controller on /grasp_pose (geometry_msgs/msg/PoseStamped), reliability reliable, durability volatile

## B3

3 recordings.

- new: /camera/image_raw is silent
- new: /cycle_count is silent
- new: /detections is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No detections received for # s
- new: log object_detector [30] No image received for # s
- new: parameter /object_detector qos_overrides./camera/image_raw.subscription.depth = 5 (depth for subscription `/camera/image_raw` with id `None`)
- new: parameter /object_detector qos_overrides./camera/image_raw.subscription.durability = volatile (durability for subscription `/camera/image_raw` with id `None`)
- new: parameter /object_detector qos_overrides./camera/image_raw.subscription.history = keep_last (history for subscription `/camera/image_raw` with id `None`)
- new: parameter /object_detector qos_overrides./camera/image_raw.subscription.reliability = best_effort (reliability for subscription `/camera/image_raw` with id `None`)
- new: subscriber /object_detector on /camera/image_raw (sensor_msgs/msg/Image), reliability best_effort, durability volatile
- gone: /cycle_count is heard
- gone: /detections is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent
- gone: frame object in camera_optical_frame on /tf
- gone: parameter /object_detector qos_overrides./camera/image.subscription.depth = 5 (depth for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.durability = volatile (durability for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.history = keep_last (history for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.reliability = best_effort (reliability for subscription `/camera/image` with id `None`)
- gone: subscriber /object_detector on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile

## B4

3 recordings.

- new: /cycle_count is silent
- new: /target_pose is silent
- new: parameter /arm_controller qos_overrides./target_pose.subscription.depth = 10 (qos policy {depth} for subscription {/target_pose})
- new: parameter /arm_controller qos_overrides./target_pose.subscription.durability = volatile (qos policy {durability} for subscription {/target_pose})
- new: parameter /arm_controller qos_overrides./target_pose.subscription.history = keep_last (qos policy {history} for subscription {/target_pose})
- new: parameter /arm_controller qos_overrides./target_pose.subscription.reliability = reliable (qos policy {reliability} for subscription {/target_pose})
- new: subscriber /arm_controller on /target_pose (geometry_msgs/msg/PoseStamped), reliability reliable, durability volatile
- gone: /cycle_count is heard
- gone: parameter /arm_controller qos_overrides./grasp_pose.subscription.depth = 10 (qos policy {depth} for subscription {/grasp_pose})
- gone: parameter /arm_controller qos_overrides./grasp_pose.subscription.durability = volatile (qos policy {durability} for subscription {/grasp_pose})
- gone: parameter /arm_controller qos_overrides./grasp_pose.subscription.history = keep_last (qos policy {history} for subscription {/grasp_pose})
- gone: parameter /arm_controller qos_overrides./grasp_pose.subscription.reliability = reliable (qos policy {reliability} for subscription {/grasp_pose})
- gone: subscriber /arm_controller on /grasp_pose (geometry_msgs/msg/PoseStamped), reliability reliable, durability volatile

## B5

3 recordings.

- new: /camera/image is silent
- new: /cycle_count is silent
- new: /detections is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No detections received for # s
- new: log object_detector [30] No image received for # s
- gone: /camera/image is heard
- gone: /camera_driver answers
- gone: /cycle_count is heard
- gone: /detections is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent
- gone: frame object in camera_optical_frame on /tf
- gone: node /camera_driver
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.depth = 5 (qos policy {depth} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.durability = volatile (qos policy {durability} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.history = keep_last (qos policy {history} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.reliability = best_effort (qos policy {reliability} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.depth = 1000 (qos policy {depth} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.durability = volatile (qos policy {durability} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.history = keep_last (qos policy {history} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.reliability = reliable (qos policy {reliability} for publisher {/parameter_events})
- gone: parameter /camera_driver start_type_description_service = True (Start the ~/get_type_description service for this node.)
- gone: parameter /camera_driver use_sim_time = False ()
- gone: publisher /camera_driver on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile
- gone: publisher /camera_driver on /rosout (rcl_interfaces/msg/Log), reliability reliable, durability transient_local, lifespan_ns 10000000000

## B6

3 recordings.

- new: /cycle_count is silent
- new: /grasp_pose is silent
- gone: /cycle_count is heard
- gone: /grasp_planner answers
- gone: /grasp_pose is heard
- gone: node /grasp_planner
- gone: parameter /grasp_planner qos_overrides./detections.subscription.depth = 10 (qos policy {depth} for subscription {/detections})
- gone: parameter /grasp_planner qos_overrides./detections.subscription.durability = volatile (qos policy {durability} for subscription {/detections})
- gone: parameter /grasp_planner qos_overrides./detections.subscription.history = keep_last (qos policy {history} for subscription {/detections})
- gone: parameter /grasp_planner qos_overrides./detections.subscription.reliability = reliable (qos policy {reliability} for subscription {/detections})
- gone: parameter /grasp_planner qos_overrides./grasp_pose.publisher.depth = 10 (qos policy {depth} for publisher {/grasp_pose})
- gone: parameter /grasp_planner qos_overrides./grasp_pose.publisher.durability = volatile (qos policy {durability} for publisher {/grasp_pose})
- gone: parameter /grasp_planner qos_overrides./grasp_pose.publisher.history = keep_last (qos policy {history} for publisher {/grasp_pose})
- gone: parameter /grasp_planner qos_overrides./grasp_pose.publisher.reliability = reliable (qos policy {reliability} for publisher {/grasp_pose})
- gone: parameter /grasp_planner qos_overrides./parameter_events.publisher.depth = 1000 (qos policy {depth} for publisher {/parameter_events})
- gone: parameter /grasp_planner qos_overrides./parameter_events.publisher.durability = volatile (qos policy {durability} for publisher {/parameter_events})
- gone: parameter /grasp_planner qos_overrides./parameter_events.publisher.history = keep_last (qos policy {history} for publisher {/parameter_events})
- gone: parameter /grasp_planner qos_overrides./parameter_events.publisher.reliability = reliable (qos policy {reliability} for publisher {/parameter_events})
- gone: parameter /grasp_planner qos_overrides./tf.subscription.depth = 100 (qos policy {depth} for subscription {/tf})
- gone: parameter /grasp_planner qos_overrides./tf.subscription.durability = volatile (qos policy {durability} for subscription {/tf})
- gone: parameter /grasp_planner qos_overrides./tf.subscription.history = keep_last (qos policy {history} for subscription {/tf})
- gone: parameter /grasp_planner qos_overrides./tf.subscription.reliability = reliable (qos policy {reliability} for subscription {/tf})
- gone: parameter /grasp_planner qos_overrides./tf_static.subscription.depth = 100 (qos policy {depth} for subscription {/tf_static})
- gone: parameter /grasp_planner qos_overrides./tf_static.subscription.history = keep_last (qos policy {history} for subscription {/tf_static})
- gone: parameter /grasp_planner qos_overrides./tf_static.subscription.reliability = reliable (qos policy {reliability} for subscription {/tf_static})
- gone: parameter /grasp_planner start_type_description_service = True (Start the ~/get_type_description service for this node.)
- gone: parameter /grasp_planner use_sim_time = False ()
- gone: publisher /grasp_planner on /grasp_pose (geometry_msgs/msg/PoseStamped), reliability reliable, durability volatile
- gone: publisher /grasp_planner on /rosout (rcl_interfaces/msg/Log), reliability reliable, durability transient_local, lifespan_ns 10000000000
- gone: subscriber /grasp_planner on /detections (vision_msgs/msg/Detection2DArray), reliability reliable, durability volatile
- gone: subscriber /grasp_planner on /tf (tf2_msgs/msg/TFMessage), reliability reliable, durability volatile
- gone: subscriber /grasp_planner on /tf_static (tf2_msgs/msg/TFMessage), reliability reliable, durability transient_local

## B7

3 recordings.

- new: parameter /camera_driver frame_rate = 10.0 (Images published per second)
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)

## B8

3 recordings.

- new: parameter /arm_controller publish_rate = 10.0 (Joint states published per second)
- gone: parameter /arm_controller publish_rate = 50.0 (Joint states published per second)

## B9

3 recordings.

- new: /cycle_count is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No target published for # s: transform panda_link0 -> object is # s old
- gone: /cycle_count is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent

## B10

3 recordings.

- new: parameter /robot_state_publisher publish_frequency = 0.2 ()
- gone: parameter /robot_state_publisher publish_frequency = 20.0 ()

## H1

1 recording.

- new: /cycle_count is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No target published for # s: transform panda_link0 -> panda_hand is # s old
- gone: /cycle_count is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent

## H2

1 recording.

- new: /cycle_count is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No target published for # s: transform panda_link0 -> object is # s old
- gone: /cycle_count is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent

## H3

1 recording.

- new: parameter /camera_driver frame_rate = 15.0 (Images published per second)
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)

## H4

1 recording.

- new: /cycle_count is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No target published for # s: transform panda_link0 -> object is # s old
- new: parameter /camera_driver frame_rate = 15.0 (Images published per second)
- gone: /cycle_count is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)

## H5

1 recording.

- new: /rosout is heard
- new: log arm_controller [20] Target received, starting to pick and place
- new: log arm_controller [30] No recent target, holding the home pose
- new: parameter /arm_controller publish_rate = 10.0 (Joint states published per second)
- new: parameter /robot_state_publisher publish_frequency = 0.2 ()
- gone: /rosout is silent
- gone: parameter /arm_controller publish_rate = 50.0 (Joint states published per second)
- gone: parameter /robot_state_publisher publish_frequency = 20.0 ()

## H6

1 recording.

- new: parameter /arm_controller publish_rate = 1.0 (Joint states published per second)
- gone: parameter /arm_controller publish_rate = 50.0 (Joint states published per second)

## H7

1 recording.

- new: /vision_node answers
- new: node /vision_node
- new: parameter /vision_node qos_overrides./camera/image.subscription.depth = 5 (depth for subscription `/camera/image` with id `None`)
- new: parameter /vision_node qos_overrides./camera/image.subscription.durability = volatile (durability for subscription `/camera/image` with id `None`)
- new: parameter /vision_node qos_overrides./camera/image.subscription.history = keep_last (history for subscription `/camera/image` with id `None`)
- new: parameter /vision_node qos_overrides./camera/image.subscription.reliability = best_effort (reliability for subscription `/camera/image` with id `None`)
- new: parameter /vision_node qos_overrides./detections.publisher.depth = 10 (depth for publisher `/detections` with id `None`)
- new: parameter /vision_node qos_overrides./detections.publisher.durability = volatile (durability for publisher `/detections` with id `None`)
- new: parameter /vision_node qos_overrides./detections.publisher.history = keep_last (history for publisher `/detections` with id `None`)
- new: parameter /vision_node qos_overrides./detections.publisher.reliability = reliable (reliability for publisher `/detections` with id `None`)
- new: parameter /vision_node start_type_description_service = True (If enabled, start the ~/get_type_description service.)
- new: parameter /vision_node use_sim_time = False ()
- new: publisher /vision_node on /detections (vision_msgs/msg/Detection2DArray), reliability reliable, durability volatile
- new: publisher /vision_node on /rosout (rcl_interfaces/msg/Log), reliability reliable, durability transient_local, lifespan_ns 10000000000
- new: publisher /vision_node on /tf (tf2_msgs/msg/TFMessage), reliability reliable, durability volatile
- new: subscriber /vision_node on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile
- gone: /object_detector answers
- gone: node /object_detector
- gone: parameter /object_detector qos_overrides./camera/image.subscription.depth = 5 (depth for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.durability = volatile (durability for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.history = keep_last (history for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./camera/image.subscription.reliability = best_effort (reliability for subscription `/camera/image` with id `None`)
- gone: parameter /object_detector qos_overrides./detections.publisher.depth = 10 (depth for publisher `/detections` with id `None`)
- gone: parameter /object_detector qos_overrides./detections.publisher.durability = volatile (durability for publisher `/detections` with id `None`)
- gone: parameter /object_detector qos_overrides./detections.publisher.history = keep_last (history for publisher `/detections` with id `None`)
- gone: parameter /object_detector qos_overrides./detections.publisher.reliability = reliable (reliability for publisher `/detections` with id `None`)
- gone: parameter /object_detector start_type_description_service = True (If enabled, start the ~/get_type_description service.)
- gone: parameter /object_detector use_sim_time = False ()
- gone: publisher /object_detector on /detections (vision_msgs/msg/Detection2DArray), reliability reliable, durability volatile
- gone: publisher /object_detector on /rosout (rcl_interfaces/msg/Log), reliability reliable, durability transient_local, lifespan_ns 10000000000
- gone: publisher /object_detector on /tf (tf2_msgs/msg/TFMessage), reliability reliable, durability volatile
- gone: subscriber /object_detector on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile

## H8

1 recording.

- new: /camera/image is silent
- new: /camera_driver does not answer
- new: /cycle_count is silent
- new: /detections is silent
- new: /grasp_pose is silent
- new: /rosout is heard
- new: log grasp_planner [30] No detections received for # s
- new: log object_detector [30] No image received for # s
- gone: /camera/image is heard
- gone: /camera_driver answers
- gone: /cycle_count is heard
- gone: /detections is heard
- gone: /grasp_pose is heard
- gone: /rosout is silent
- gone: frame object in camera_optical_frame on /tf
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.depth = 5 (qos policy {depth} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.durability = volatile (qos policy {durability} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.history = keep_last (qos policy {history} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./camera/image.publisher.reliability = best_effort (qos policy {reliability} for publisher {/camera/image})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.depth = 1000 (qos policy {depth} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.durability = volatile (qos policy {durability} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.history = keep_last (qos policy {history} for publisher {/parameter_events})
- gone: parameter /camera_driver qos_overrides./parameter_events.publisher.reliability = reliable (qos policy {reliability} for publisher {/parameter_events})
- gone: parameter /camera_driver start_type_description_service = True (Start the ~/get_type_description service for this node.)
- gone: parameter /camera_driver use_sim_time = False ()

## N2

10 recordings.

- new: /image_monitor answers
- new: /image_stats is heard
- new: node /image_monitor
- new: parameter /image_monitor start_type_description_service = True (If enabled, start the ~/get_type_description service.)
- new: parameter /image_monitor use_sim_time = False ()
- new: publisher /image_monitor on /image_stats (std_msgs/msg/Float32), reliability reliable, durability volatile
- new: publisher /image_monitor on /rosout (rcl_interfaces/msg/Log), reliability reliable, durability transient_local, lifespan_ns 10000000000
- new: subscriber /image_monitor on /camera/image (sensor_msgs/msg/Image), reliability best_effort, durability volatile

## N3

10 recordings.

- new: parameter /grasp_planner qos_overrides./detections.subscription.reliability = best_effort (qos policy {reliability} for subscription {/detections})
- new: subscriber /grasp_planner on /detections (vision_msgs/msg/Detection2DArray), reliability best_effort, durability volatile
- gone: parameter /grasp_planner qos_overrides./detections.subscription.reliability = reliable (qos policy {reliability} for subscription {/detections})
- gone: subscriber /grasp_planner on /detections (vision_msgs/msg/Detection2DArray), reliability reliable, durability volatile

## N4

10 recordings.

- new: parameter /camera_driver frame_rate = 27.0 (Images published per second)
- gone: parameter /camera_driver frame_rate = 30.0 (Images published per second)

## Telling words

None.
