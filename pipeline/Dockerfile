FROM ros:jazzy

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      python3-numpy \
      ros-jazzy-moveit-resources-panda-description \
      ros-jazzy-robot-state-publisher \
      ros-jazzy-tf2-ros \
      ros-jazzy-tf2-ros-py \
      ros-jazzy-vision-msgs \
      ros-jazzy-xacro \
 && rm -rf /var/lib/apt/lists/*

ENV RMW_IMPLEMENTATION=rmw_fastrtps_cpp

COPY demo_perception /ws/src/demo_perception
COPY demo_pipeline /ws/src/demo_pipeline
RUN . /opt/ros/jazzy/setup.sh \
 && cd /ws \
 && colcon build \
 && rm -rf build log

# Makes the workspace available to the pipeline and to `docker exec ... /ros_entrypoint.sh`.
COPY entrypoint.sh /ros_entrypoint.sh

CMD ["ros2", "launch", "demo_pipeline", "pipeline.launch.py"]
