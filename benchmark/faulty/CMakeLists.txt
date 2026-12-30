cmake_minimum_required(VERSION 3.22)
project(faulty_executables CXX)

set(CMAKE_CXX_STANDARD 17)
add_compile_options(-Wall -Wextra -Wpedantic)
find_package(demo_pipeline REQUIRED)

# Each is installed as <node>/<fault>/, laid out like the pipeline's workspace, with the name of
# the executable that it replaces.
foreach(faulty camera_driver/late_stamps camera_driver/hangs arm_controller/late_stamps)
  get_filename_component(node ${faulty} DIRECTORY)
  string(REPLACE "/" "_" target ${faulty})
  add_executable(${target} ${faulty}.cpp)
  target_link_libraries(${target} demo_pipeline::demo_pipeline)
  install(PROGRAMS $<TARGET_FILE:${target}>
    DESTINATION ${faulty}/demo_pipeline/lib/demo_pipeline RENAME ${node})
endforeach()

foreach(faulty object_detector/late_transforms object_detector/skips_frames)
  install(PROGRAMS ${faulty}.py
    DESTINATION ${faulty}/demo_perception/lib/demo_perception RENAME object_detector)
endforeach()
