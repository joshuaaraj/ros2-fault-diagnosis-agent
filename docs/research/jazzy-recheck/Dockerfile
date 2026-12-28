# Test image for the Jazzy recheck. Build: docker build -t jazzy-recheck:local .
FROM ros:jazzy@sha256:87607f86c5b50042f4f0c966554e0e0b8ebf31b95834b7fd37855a81995be363
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ros-jazzy-rmw-cyclonedds-cpp ros-jazzy-moveit-resources-panda-description \
 && rm -rf /var/lib/apt/lists/*
COPY cpp /ws/src/recheck
RUN . /opt/ros/jazzy/setup.sh && cd /ws \
 && colcon build --cmake-args -DCMAKE_BUILD_TYPE=Release && rm -rf build log
