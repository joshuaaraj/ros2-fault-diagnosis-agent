#!/bin/bash
# Runs INSIDE a container. Usage: graph_tests.sh kill|hang|qos|discovery|override|rosout|keepall
. /ws/install/setup.sh
G="python3 /scripts/graph.py" ST="python3 /scripts/stub.py" N=/ws/install/recheck/lib/recheck/node
case $1 in
kill)  # SIGKILL after $2 s: a running observer, and one started 2 s later
  $ST talk >/dev/null 2>&1 & p=$!
  $G watch stub 45 & w=$!
  sleep ${2:-5}; kill -9 $p; echo "KILL $(date +%s.%N)"; sleep 2; $G fresh stub 4; wait $w;;
hang)  # C++ node blocks in a callback after 5 s; the observer starts 35 s later
  $N --ros-args -p hang_after_s:=5.0 & $G watch cam 42 & w=$!; sleep 40; $G fresh cam 4; wait $w;;
qos)   # best-effort publisher, reliable subscriber, both remapped
  $N --ros-args -r image:=/camera/image -r __node:=camera_driver 2>/dev/null &
  $N --ros-args -r image:=/camera/image -r __node:=detector -p listen:=true 2>/dev/null &
  $N --ros-args -r image:=/camera/image_raw -r __node:=remapped -p listen:=true 2>/dev/null &
  sleep 3; $G qos /camera/image 3; echo "-- image_raw"; $G qos /camera/image_raw 3; $G rosout 3;;
discovery)  # 21 nodes, three observers one after another
  for i in $(seq 21); do $ST talk --ros-args -r __node:=n$i -r topic:=/t$i >/dev/null 2>&1 & done
  sleep 12; for i in 1 2 3 4; do $G settle 21 15; done;;
override)  # override durability and reliability, with durability opted in and not
  for o in true false; do
    $N --ros-args -r image:=/camera/image -r __node:=sub_opt_in_$o -p listen:=true -p opt_in_durability:=$o \
      -p qos_overrides./camera/image.subscription.durability:=transient_local \
      -p qos_overrides./camera/image.subscription.reliability:=best_effort 2>/dev/null &
  done
  sleep 3; $G qos /camera/image 3; $G fresh sub_opt_in_true 3;;
rosout)  # log once, then join 5 s and 20 s after the node started
  $N --ros-args -p listen:=true 2>/dev/null & $ST talk 2>/dev/null &
  sleep 5; $G rosout 3; sleep 12; echo "-- 20 s"; $G rosout 3;;
keepall)  # $2: subscriber that sleeps (stall, stall_be, stall_all) or is frozen (freeze, freeze_be); $3: publisher KEEP_ALL?
  $N --ros-args -p reliable:=true -p keep_all:=$3 -p rate:=500.0 -p width:=64 -p height:=48 -p log:=/tmp/l 2>/dev/null &
  sleep 3; m=${2/freeze/stall}; $ST $m & s=$!; sleep 4; [ $m = $2 ] || kill -STOP $s; sleep 25
  python3 -c "
r = [l.split() for l in open('/tmp/l')]; ms = [float(x[2]) for x in r]
print('$2 keep_all=$3: sent', len(r), 'publish() max %.1f ms, over 50 ms:' % max(ms), sum(m > 50 for m in ms), 'failed:', sum(len(x) > 3 for x in r))";;
esac
kill -9 $(jobs -p) 2>/dev/null; exit 0
