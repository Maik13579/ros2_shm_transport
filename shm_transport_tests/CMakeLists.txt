cmake_minimum_required(VERSION 3.16)
project(shm_transport_tests)
find_package(ament_cmake REQUIRED)

if(BUILD_TESTING)
  find_package(shm_transport REQUIRED)
  find_package(ament_cmake_pytest REQUIRED)
  add_executable(shm_transport_test_peer src/interop_peer.cpp)
  target_link_libraries(shm_transport_test_peer shm_transport::shm_transport)
  target_compile_options(shm_transport_test_peer PRIVATE -Wall -Wextra -Wpedantic)
  ament_add_pytest_test(test_interop test/test_interop.py TIMEOUT 90
    ENV "SHM_TRANSPORT_TEST_PEER=$<TARGET_FILE:shm_transport_test_peer>"
        "ROS_LOG_DIR=${CMAKE_CURRENT_BINARY_DIR}/ros_logs"
        "RMW_IMPLEMENTATION=rmw_fastrtps_cpp"
        "ROS_DOMAIN_ID=224"
  )
  ament_add_pytest_test(test_cli test/test_cli.py TIMEOUT 180
    ENV "SHM_TRANSPORT_TEST_PEER=$<TARGET_FILE:shm_transport_test_peer>"
        "ROS_LOG_DIR=${CMAKE_CURRENT_BINARY_DIR}/cli_ros_logs"
        "RMW_IMPLEMENTATION=rmw_fastrtps_cpp"
        "ROS_DOMAIN_ID=229"
  )
endif()

install(FILES README.md DESTINATION share/${PROJECT_NAME})
ament_package()
