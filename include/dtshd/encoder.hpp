#pragma once
#include "bitstream.hpp"
#include "wav.hpp"
#include <string>

namespace dtshd {
struct EncodeOptions {
    int predictor = -1; // -1: choose fixed order 0..3; 0..3: requested fixed order
    std::string entropy = "auto"; // auto, linear, rice
};
struct StreamConfig {
    AudioFormat audio;
    unsigned rate_index = 0, clock_code = 0, frame_samples = 0, segment_samples = 0;
    unsigned reference_ticks = 512;
    bool core_present = false;
    uint32_t xll_mask = 0;
    uint16_t exss_mask = 0;
    std::vector<unsigned> input_channel;
};
uint32_t layout_mask(const std::string& name);
StreamConfig configure(AudioFormat audio, const std::string& layout);
struct EncodeStats { uint64_t orders[4]{}, linear_segments = 0, rice_segments = 0; };
Bytes encode_frame(const StreamConfig& config, std::span<const int32_t> interleaved,
                   const EncodeOptions& options, EncodeStats& stats);
}
