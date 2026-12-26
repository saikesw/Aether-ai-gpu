cmake_minimum_required(VERSION 3.16)
project(aether_gpu_native_c VERSION 3.0.0 LANGUAGES C)

if(NOT MSVC)
  message(FATAL_ERROR "This project targets MSVC C11 on Windows (WinHTTP, DPAPI, GDI, Win32).")
endif()
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_STANDARD_REQUIRED ON)
set(CMAKE_C_EXTENSIONS OFF)
if(NOT CMAKE_BUILD_TYPE AND NOT CMAKE_CONFIGURATION_TYPES)
  set(CMAKE_BUILD_TYPE Release)
endif()
add_compile_options(/utf-8 /W3)

add_library(aether_hook_stub SHARED src/aether_hook_stub.c)
target_compile_definitions(aether_hook_stub PRIVATE AETHER_HOOK_EXPORTS _CRT_SECURE_NO_WARNINGS)
target_link_libraries(aether_hook_stub PRIVATE user32)
set_target_properties(aether_hook_stub PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin" ARCHIVE_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")

add_executable(aether_3d_app src/aether_3d_app.c src/aeth_program.c)
target_compile_definitions(aether_3d_app PRIVATE _CRT_SECURE_NO_WARNINGS)
target_link_libraries(aether_3d_app PRIVATE aether_hook_stub)
set_target_properties(aether_3d_app PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")

add_executable(aether_c_gpu
  src/main.c src/aether_gpu_core.c src/aether_pipeline.c src/aeth_cache.c src/aeth_program.c
  src/aeth_ai.c src/aeth_selftest.c src/win32_ui.c src/overlay.c src/pipe_server.c)
target_compile_definitions(aether_c_gpu PRIVATE _CRT_SECURE_NO_WARNINGS UNICODE _UNICODE)
target_link_libraries(aether_c_gpu PRIVATE winhttp crypt32 gdi32 user32 advapi32 shell32)
set_target_properties(aether_c_gpu PROPERTIES RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")

# driver_iddcx_blueprint/ is documentation/reference only and is deliberately never a target.
