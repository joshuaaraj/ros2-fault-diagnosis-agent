cmake_minimum_required(VERSION 3.22)
project(demo_pipeline)

if(NOT CMAKE_BUILD_TYPE)
  set(CMAKE_BUILD_TYPE Release)
endif()
set(CMAKE_CXX_STANDARD 17)
add_compile_options(-Wall -Wextra -Wpedantic)

set(DEPENDENCIES geometry_msgs rclcpp sensor_msgs std_msgs tf2_ros vision_msgs)
find_package(ament_cmake REQUIRED)
foreach(dependency ${DEPENDENCIES})
  find_package(${dependency} REQUIRED)
endforeach()

# The node classes are a library so that other packages can derive from them.
set(NODES camera_driver grasp_planner arm_controller)
list(TRANSFORM NODES PREPEND src/ OUTPUT_VARIABLE NODE_SOURCES)
list(TRANSFORM NODE_SOURCES APPEND .cpp)
add_library(${PROJECT_NAME} SHARED ${NODE_SOURCES})
target_include_directories(${PROJECT_NAME} PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include/${PROJECT_NAME}>)
ament_target_dependencies(${PROJECT_NAME} PUBLIC ${DEPENDENCIES})

foreach(node ${NODES})
  add_executable(${node} src/${node}_main.cpp)
  target_link_libraries(${node} ${PROJECT_NAME})
endforeach()

install(DIRECTORY include/ DESTINATION include/${PROJECT_NAME})
install(TARGETS ${PROJECT_NAME} EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
install(TARGETS ${NODES} DESTINATION lib/${PROJECT_NAME})
install(DIRECTORY launch urdf DESTINATION share/${PROJECT_NAME})

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_dependencies(${DEPENDENCIES})
ament_package()
