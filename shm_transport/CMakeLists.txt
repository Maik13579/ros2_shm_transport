cmake_minimum_required(VERSION 3.16)
project(shm_transport)

if(NOT CMAKE_SYSTEM_NAME STREQUAL "Linux")
  message(FATAL_ERROR "shm_transport currently supports Linux only")
endif()
find_package(ament_cmake REQUIRED)
find_package(rclcpp REQUIRED)
find_package(shm_transport_interfaces REQUIRED)

add_library(${PROJECT_NAME} SHARED
  src/mapped_region.cpp
  src/metadata.cpp
  src/shm_handle.cpp
  src/shm_ring_buffer.cpp
)
target_compile_features(${PROJECT_NAME} PUBLIC cxx_std_17)
target_compile_options(${PROJECT_NAME} PRIVATE -Wall -Wextra -Wpedantic)
target_include_directories(${PROJECT_NAME} PUBLIC
  $<BUILD_INTERFACE:${CMAKE_CURRENT_SOURCE_DIR}/include>
  $<INSTALL_INTERFACE:include>
)
target_link_libraries(${PROJECT_NAME} PUBLIC rclcpp::rclcpp ${shm_transport_interfaces_TARGETS})
install(TARGETS ${PROJECT_NAME} EXPORT export_${PROJECT_NAME}
  ARCHIVE DESTINATION lib LIBRARY DESTINATION lib RUNTIME DESTINATION bin)
install(DIRECTORY include/ DESTINATION include)

if(BUILD_TESTING)
  find_package(ament_cmake_gtest REQUIRED)
  find_package(rclcpp_lifecycle REQUIRED)
  ament_add_gtest(test_ring_buffer test/test_ring_buffer.cpp)
  target_link_libraries(test_ring_buffer ${PROJECT_NAME})
  ament_add_gtest(test_ros_transport test/test_ros_transport.cpp)
  target_link_libraries(test_ros_transport ${PROJECT_NAME} rclcpp_lifecycle::rclcpp_lifecycle)
  set_tests_properties(test_ros_transport PROPERTIES
    ENVIRONMENT "ROS_LOG_DIR=${CMAKE_CURRENT_BINARY_DIR}/ros_logs;RMW_IMPLEMENTATION=rmw_fastrtps_cpp;ROS_DOMAIN_ID=223")
endif()

ament_export_targets(export_${PROJECT_NAME} HAS_LIBRARY_TARGET)
ament_export_dependencies(rclcpp shm_transport_interfaces)
install(FILES README.md DESTINATION share/${PROJECT_NAME})
ament_package()
