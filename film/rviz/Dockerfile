FROM ros:jazzy

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg \
      fonts-dejavu-core \
      ros-jazzy-moveit-resources-panda-description \
      ros-jazzy-rviz2 \
      x11-xserver-utils \
      xterm \
      xvfb \
 && rm -rf /var/lib/apt/lists/*

# UDP only: shared memory doesn't work here, as RViz runs as another user than the pipeline.
ENV RMW_IMPLEMENTATION=rmw_fastrtps_cpp \
    FASTDDS_BUILTIN_TRANSPORTS=UDPv4

# Rendering in software needs no GPU driver in the container, and is fast enough for one arm.
ENV LIBGL_ALWAYS_SOFTWARE=1 \
    QT_X11_NO_MITSHM=1 \
    HOME=/tmp

COPY relay.py film.rviz start.sh /film/
CMD ["/film/start.sh"]
