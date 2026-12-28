#!/bin/bash
# One probe run against one image publisher, in two containers.
# Usage: probe_case.sh ID PROBE(py|cpp) SHARE(both|net) WINDOW_S SLEEP_MS "CAMERA PARAMS" [RMW]
# ID (1-100) is also the ROS domain, so cases don't discover each other.
set -u; here=$(cd "$(dirname "$0")" && pwd)
id=$1 probe=$2 share=$3 win=$4 slp=$5 cam=$6 rmw=${7:-rmw_fastrtps_cpp}
out=${OUT:?set OUT to a results folder}; t=jazzy-recheck-t$id p=jazzy-recheck-p$id
env="-e ROS_DOMAIN_ID=$id -e RMW_IMPLEMENTATION=$rmw"
docker network inspect jazzy-recheck-net >/dev/null 2>&1 || docker network create --internal jazzy-recheck-net >/dev/null
args=$(for x in $cam; do echo -n "-p $x "; done)
docker run -d --rm --name $t --network jazzy-recheck-net --ipc shareable $env -v "$out:/out" jazzy-recheck:local \
  bash -c ". /ws/install/setup.sh; exec /ws/install/recheck/lib/recheck/node --ros-args $args -p log:=/out/$id.log -r image:=/camera/image" >/dev/null
sleep 4
ipc=""; [ "$share" = both ] && ipc="--ipc container:$t"
case $probe in py) cmd="python3 /scripts/probe.py";; cpp) cmd="/ws/install/recheck/lib/recheck/probe";; esac
docker run --rm --name $p --network container:$t $ipc $env -v "$here:/scripts:ro" jazzy-recheck:local \
  bash -c ". /ws/install/setup.sh; $cmd $win $slp /camera/image=sensor_msgs/msg/Image" >"$out/$id.json" 2>"$out/$id.err"
docker kill $t >/dev/null
python3 -I - "$out/$id.json" "$out/$id.log" "$id $probe $share sleep=$slp [$cam] $rmw" <<'P'
import json, sys
r = json.load(open(sys.argv[1])); s = [int(l.split()[1]) for l in open(sys.argv[2])]
sent = [x for x in s if r['w0'] <= x <= r['w1']]
print(sys.argv[3], '| sent', len(sent), 'cpu%', r['cpu_pct'], json.dumps([{k: v for k, v in d.items() if k not in ('t0','t1')} for t in r['topics'].values() for d in t]))
P
