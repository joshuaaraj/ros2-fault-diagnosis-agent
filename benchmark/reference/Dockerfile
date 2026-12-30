# The tool's image with what it needs to reach the reference model. run_all.py builds it.
ARG TOOL_IMAGE=fault-diagnosis
FROM python:3.12-slim AS sdk
RUN pip install --no-cache-dir --target /sdk anthropic==2.25.0

FROM ${TOOL_IMAGE}
# Both images have Python 3.12.
COPY --from=sdk /sdk /opt/anthropic
ENV PYTHONPATH=/opt/fault-diagnosis:/opt/anthropic
