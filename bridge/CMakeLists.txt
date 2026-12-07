# s100bridge: the OpenS100 view behind a C interface, one DLL the QGIS plugin loads.
#
# OpenS100 and what it needs (Skia, HDF5, libxml2, LuaJIT ...) are linked into the DLL (a static
# vcpkg triplet): QGIS has its own HDF5, libxml2 and FreeType in the process, and a DLL of the
# same name would be taken for ours.
#
# Built by ../build.ps1.
cmake_minimum_required(VERSION 3.24)
project(s100bridge VERSION 0.1.0 LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)

find_package(opens100 CONFIG REQUIRED)

add_library(s100bridge SHARED s100bridge.cpp s100bridge.h)
target_compile_definitions(s100bridge PRIVATE S100Q_BUILD)
target_link_libraries(s100bridge PRIVATE opens100::view-skia)
if(MSVC)
    target_compile_options(s100bridge PRIVATE /utf-8 /W4)
endif()

# The plugin loads the DLL from its own bin directory.
set(S100BRIDGE_PLUGIN_BIN "${CMAKE_CURRENT_SOURCE_DIR}/../plugin/opens100_qgis/bin")
add_custom_command(TARGET s100bridge POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory "${S100BRIDGE_PLUGIN_BIN}"
    COMMAND ${CMAKE_COMMAND} -E copy_if_different "$<TARGET_FILE:s100bridge>" "${S100BRIDGE_PLUGIN_BIN}/"
    VERBATIM)
