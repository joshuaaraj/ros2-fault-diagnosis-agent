#!/bin/bash
# RViz runs in a ROS domain of its own, so that its nodes don't show up among the pipeline's.
python3 /film/relay.py &
ROS_DOMAIN_ID=1 exec rviz2 -d /film/film.rviz -t RViz
