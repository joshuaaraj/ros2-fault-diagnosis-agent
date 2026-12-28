#!/bin/bash
# One probe on every topic of a stand-in demo pipeline, using the stock robot_state_publisher and the Panda.
# Usage: pipeline_case.sh ID PROBE(py|cpp) WINDOW_S SLEEP_MS PUBLISH_FREQUENCY   (SLEEP_MS applies to every message)
set -u; here=$(cd "$(dirname "$0")" && pwd)
id=$1 probe=$2 win=$3 slp=$4 freq=$5; t=jazzy-recheck-t$id
docker network inspect jazzy-recheck-net >/dev/null 2>&1 || docker network create --internal jazzy-recheck-net >/dev/null
run="docker run --rm -e ROS_DOMAIN_ID=$id -v $here:/scripts:ro"
$run -d --name $t --network jazzy-recheck-net --ipc shareable jazzy-recheck:local bash -c "
. /ws/install/setup.sh
/ws/install/recheck/lib/recheck/node --ros-args -r image:=/camera/image &
python3 /scripts/stub.py pipe --ros-args -r __node:=pipe & python3 /scripts/stub.py tf 30 --ros-args -r __node:=object_detector &
exec ros2 run robot_state_publisher robot_state_publisher /opt/ros/jazzy/share/moveit_resources_panda_description/urdf/panda.urdf \
  --ros-args -p publish_frequency:=$freq" >/dev/null
sleep 5
case $probe in py) cmd="python3 /scripts/probe.py";; cpp) cmd="/ws/install/recheck/lib/recheck/probe";; esac
$run --name jazzy-recheck-p$id --network container:$t --ipc container:$t jazzy-recheck:local bash -c ". /ws/install/setup.sh
$cmd $win $slp /camera/image=sensor_msgs/msg/Image /detections=geometry_msgs/msg/PoseStamped /grasp_pose=geometry_msgs/msg/PoseStamped \
 /joint_states=sensor_msgs/msg/JointState /tf=tf2_msgs/msg/TFMessage /cycle_count=std_msgs/msg/UInt32
[ $id = 60 ] && for x in /tf /tf_static /joint_states /robot_description; do echo \"== \$x\"; python3 /scripts/graph.py qos \$x 2; done" 2>&1 | sed "s/^/[$id $probe sleep=$slp freq=$freq] /"
docker logs $t 2>&1 | grep -v "^$" | tail -4; docker kill $t >/dev/null
