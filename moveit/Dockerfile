FROM ros:jazzy

# Everything that the stock demo's launch file starts, apart from RViz, which needs a display.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ros-jazzy-joint-state-broadcaster \
      ros-jazzy-joint-trajectory-controller \
      ros-jazzy-moveit-configs-utils \
      ros-jazzy-moveit-planners \
      ros-jazzy-moveit-resources-panda-moveit-config \
      ros-jazzy-moveit-ros-move-group \
      ros-jazzy-moveit-simple-controller-manager \
      ros-jazzy-ros2-control \
 && rm -rf /var/lib/apt/lists/*

ENV RMW_IMPLEMENTATION=rmw_fastrtps_cpp

COPY launch /moveit

# `ros:jazzy`'s own entrypoint sources ROS.
CMD ["ros2", "launch", "/moveit/headless.launch.py"]
