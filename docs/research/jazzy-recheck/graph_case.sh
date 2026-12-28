#!/bin/bash
# Usage: graph_case.sh NAME RMW TEST [ARGS]   One container, loopback only.
here=$(cd "$(dirname "$0")" && pwd); name=$1 rmw=$2; shift 2
docker run --rm --init --name jazzy-recheck-$name --network none -e RMW_IMPLEMENTATION=rmw_$rmw \
  -v "$here:/scripts:ro" jazzy-recheck:local bash /scripts/graph_tests.sh "$@" 2>&1 | sed "s/^/[$name $rmw] /"
