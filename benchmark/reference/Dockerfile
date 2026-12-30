# The tool's image with what it needs to reach the reference model. run_all.py builds it.
ARG TOOL_IMAGE=fault-diagnosis
# Pinned, so that building it again gives the same image.
FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76 AS sdk
RUN pip install --no-cache-dir --target /sdk anthropic==2.25.0

FROM ${TOOL_IMAGE}
# Both images have Python 3.12.
COPY --from=sdk /sdk /opt/anthropic
ENV PYTHONPATH=/opt/fault-diagnosis:/opt/anthropic
