cmake_minimum_required(VERSION 3.16)
project(breakline_engine LANGUAGES CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

option(BREAKLINE_NATIVE "Build with -march=native (disable for Docker and CI)" ON)

add_library(breakline_engine SHARED src/kernel.cpp)
target_include_directories(breakline_engine PUBLIC include)
target_compile_options(breakline_engine PRIVATE
  -O3
  -ffast-math
  -fno-finite-math-only
)

include(CheckCXXCompilerFlag)
check_cxx_compiler_flag(-fopenmp-simd BREAKLINE_HAS_OPENMP_SIMD)
if(BREAKLINE_HAS_OPENMP_SIMD)
  target_compile_options(breakline_engine PRIVATE -fopenmp-simd)
endif()

if(BREAKLINE_NATIVE)
  target_compile_options(breakline_engine PRIVATE -march=native)
endif()

set_target_properties(breakline_engine PROPERTIES
  LIBRARY_OUTPUT_DIRECTORY "${CMAKE_CURRENT_SOURCE_DIR}/../breakline/engine/_lib"
)
