FROM ros:jazzy

ENV RMW_IMPLEMENTATION=rmw_fastrtps_cpp \
    PYTHONPATH=/opt/fault-diagnosis \
    PYTHONUNBUFFERED=1

# The tool can only listen to message types that are installed beside it. These are the ones that
# the demo pipeline uses and `ros:jazzy` lacks.
RUN apt-get update \
    && apt-get install -y --no-install-recommends ros-jazzy-vision-msgs \
    && rm -rf /var/lib/apt/lists/*

COPY fault_diagnosis /opt/fault-diagnosis/fault_diagnosis

# `ros:jazzy`'s own entrypoint sources ROS.
WORKDIR /work
ENTRYPOINT ["/ros_entrypoint.sh", "python3", "-m", "fault_diagnosis"]
