FROM ros:jazzy

ENV RMW_IMPLEMENTATION=rmw_fastrtps_cpp \
    PYTHONPATH=/opt/fault-diagnosis \
    PYTHONUNBUFFERED=1

COPY fault_diagnosis /opt/fault-diagnosis/fault_diagnosis

# `ros:jazzy`'s own entrypoint sources ROS.
WORKDIR /work
ENTRYPOINT ["/ros_entrypoint.sh", "python3", "-m", "fault_diagnosis"]
