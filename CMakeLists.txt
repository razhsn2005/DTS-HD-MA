cmake_minimum_required(VERSION 3.24)
project(dtshdmaenc VERSION 0.5.0 LANGUAGES CXX)
set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_CXX_EXTENSIONS OFF)
if(MSVC)
  set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded$<$<CONFIG:Debug>:Debug>")
endif()
add_library(dtshd STATIC src/bitstream.cpp src/wav.cpp src/encoder.cpp src/matroska.cpp)
target_include_directories(dtshd PUBLIC include)
if(MSVC)
  target_compile_options(dtshd PRIVATE /W4 /permissive-)
else()
  target_compile_options(dtshd PRIVATE -Wall -Wextra -Wpedantic -Wconversion)
endif()
add_executable(dtshdmaenc src/main.cpp)
add_library(dtscore STATIC src/core.cpp)
target_include_directories(dtscore PUBLIC include PRIVATE DTSENC/src)
target_link_libraries(dtshdmaenc PRIVATE dtshd dtscore)
target_include_directories(dtshdmaenc PRIVATE DTSENC/src)
target_compile_definitions(dtshdmaenc PRIVATE NOMINMAX)
if(NOT MSVC)
  # Match the supplied DTSENC build; no arithmetic/fast-math changes.
  target_compile_options(dtscore PRIVATE -O2 -Wall -Wextra -Wpedantic)
endif()
if(MINGW)
  target_link_options(dtshdmaenc PRIVATE -static -static-libgcc -static-libstdc++ -municode)
endif()
include(CTest)
if(BUILD_TESTING)
  add_executable(dtsenc_reference DTSENC/src/main.cpp)
  if(MINGW)
    target_compile_options(dtsenc_reference PRIVATE -O2 -Wall -Wextra -Wpedantic)
    target_link_options(dtsenc_reference PRIVATE -static)
  endif()
  add_executable(bitstream_test tests/bitstream_test.cpp)
  target_link_libraries(bitstream_test PRIVATE dtshd)
  if(MINGW)
    target_link_options(bitstream_test PRIVATE -static -static-libgcc -static-libstdc++)
  endif()
  add_test(NAME bitstream_invariants COMMAND bitstream_test)
  find_package(Python3 COMPONENTS Interpreter REQUIRED)
  find_program(FFMPEG_EXECUTABLE ffmpeg REQUIRED)
  find_program(FFPROBE_EXECUTABLE ffprobe REQUIRED)
  set(LEGACY_DTSENC "${CMAKE_SOURCE_DIR}/dtsenc.exe" CACHE FILEPATH "Optional original Core encoder for byte-preservation tests")
  set(LEGACY_ARGUMENTS)
  if(EXISTS "${LEGACY_DTSENC}")
    list(APPEND LEGACY_ARGUMENTS --legacy "${LEGACY_DTSENC}")
  endif()
  add_test(NAME combined_roundtrip COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/combined.py --encoder $<TARGET_FILE:dtshdmaenc>
    --reference $<TARGET_FILE:dtsenc_reference> ${LEGACY_ARGUMENTS}
    --ffmpeg ${FFMPEG_EXECUTABLE} --ffprobe ${FFPROBE_EXECUTABLE}
    --work ${CMAKE_BINARY_DIR}/combined-validation)
  add_test(NAME selectable_bitrates COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/bitrates.py --encoder $<TARGET_FILE:dtshdmaenc>
    --ffmpeg ${FFMPEG_EXECUTABLE} --work ${CMAKE_BINARY_DIR}/bitrate-validation)
  add_test(NAME expanded_profiles COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/expanded.py --encoder $<TARGET_FILE:dtshdmaenc>
    --ffmpeg ${FFMPEG_EXECUTABLE} --ffprobe ${FFPROBE_EXECUTABLE}
    --work ${CMAKE_BINARY_DIR}/expanded-validation)
  add_test(NAME surround_presentations COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/surround.py --encoder $<TARGET_FILE:dtshdmaenc>
    --ffmpeg ${FFMPEG_EXECUTABLE} --ffprobe ${FFPROBE_EXECUTABLE}
    --work ${CMAKE_BINARY_DIR}/surround-validation)
  add_test(NAME gapless_playback COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/gapless.py --encoder $<TARGET_FILE:dtshdmaenc>
    --ffmpeg ${FFMPEG_EXECUTABLE} --ffprobe ${FFPROBE_EXECUTABLE}
    --work ${CMAKE_BINARY_DIR}/gapless-validation)
  add_test(NAME cli_edges COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/cli_edges.py --encoder $<TARGET_FILE:dtshdmaenc>
    --work ${CMAKE_BINARY_DIR}/cli-edges)
  add_test(NAME output_publication COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/publication.py --encoder $<TARGET_FILE:dtshdmaenc>
    --work ${CMAKE_BINARY_DIR}/publication-validation)
  add_test(NAME independent_roundtrip COMMAND ${Python3_EXECUTABLE}
    ${CMAKE_SOURCE_DIR}/tests/roundtrip.py --encoder $<TARGET_FILE:dtshdmaenc>
    --ffmpeg ${FFMPEG_EXECUTABLE} --ffprobe ${FFPROBE_EXECUTABLE}
    --work ${CMAKE_BINARY_DIR}/validation)
endif()
install(TARGETS dtshdmaenc RUNTIME DESTINATION bin)
