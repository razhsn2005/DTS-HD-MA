#pragma once
#include "encoder.hpp"
#include <ostream>

namespace dtshd {
// Restricted Matroska v4 audio muxer. One access unit per BlockGroup, no lacing.
// The DTS codec bytes are untouched; only standard container elements are added.
class MatroskaWriter {
public:
    MatroskaWriter(std::ostream& out, const StreamConfig& config, uint64_t samples,
                   unsigned delay, uint64_t frames);
    void frame(uint64_t index, std::span<const uint8_t> encoded);
    void finish();
private:
    std::ostream& out_;
    unsigned rate_, frame_samples_;
    uint64_t samples_, delay_, frames_, written_=0;
    std::streampos segment_size_pos_, segment_start_;
    uint64_t ns(uint64_t samples) const;
    void write(std::span<const uint8_t> data);
};
}
