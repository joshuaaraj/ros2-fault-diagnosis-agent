# The normal pipeline with one executable replaced by a faulty version of it, chosen with FAULTY,
# such as camera_driver/hangs. run_trial.py builds it.
ARG PIPELINE_IMAGE=demo-pipeline
FROM ${PIPELINE_IMAGE} AS build
COPY . /src
RUN . /ws/install/setup.sh \
 && cmake -S /src -B /build -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/faulty \
 && cmake --build /build -j \
 && cmake --install /build

FROM ${PIPELINE_IMAGE}
ARG FAULTY
COPY --from=build /faulty/${FAULTY}/ /ws/install/
