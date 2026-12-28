#!/bin/bash
# What the graph shows with shared network but no shared IPC. Usage: netonly_case.sh ID RMW
here=$(cd "$(dirname "$0")" && pwd); id=$1; e="-e ROS_DOMAIN_ID=$id -e RMW_IMPLEMENTATION=rmw_$2"; t=jazzy-recheck-t$id
docker network inspect jazzy-recheck-net >/dev/null 2>&1 || docker network create --internal jazzy-recheck-net >/dev/null
docker run -d --rm --name $t --network jazzy-recheck-net --ipc shareable $e jazzy-recheck:local \
  bash -c '. /ws/install/setup.sh; exec /ws/install/recheck/lib/recheck/node --ros-args -r image:=/camera/image' >/dev/null
for ipc in "" "--ipc container:$t"; do
  docker run --rm --name jazzy-recheck-p$id --network container:$t $ipc $e -v "$here:/scripts:ro" jazzy-recheck:local bash -c \
    '. /ws/install/setup.sh; python3 /scripts/graph.py qos /camera/image 10; python3 /scripts/graph.py fresh cam 10' 2>&1 | sed "s/^/[$id $2 ${ipc:-no shared ipc}] /"
done; docker kill $t >/dev/null
