# The unchanged tool, plus the message types that the MoveIt demo uses and the tool's image lacks.
FROM fault-diagnosis

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ros-jazzy-control-msgs \
      ros-jazzy-controller-manager-msgs \
      ros-jazzy-moveit-msgs \
      ros-jazzy-pal-statistics-msgs \
 && rm -rf /var/lib/apt/lists/*
