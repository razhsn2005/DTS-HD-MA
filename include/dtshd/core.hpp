#pragma once
#include "encoder.hpp"
#include <memory>

namespace dtshd {
// Supplied analysis and quantizer; adapted frame coder accepts a selected budget.
// Input is WAVE-order PCM at encoded_bits precision, with zero-filled flush frames.
enum class CoreBitrate { Default, Half, Full };
class CoreEncoder {
public:
    explicit CoreEncoder(const AudioFormat& audio, CoreBitrate bitrate = CoreBitrate::Default);
    ~CoreEncoder();
    CoreEncoder(const CoreEncoder&) = delete;
    CoreEncoder& operator=(const CoreEncoder&) = delete;
    Bytes encode(std::span<const int32_t> pcm);
    unsigned frame_samples() const;
    unsigned frame_bytes() const;
    bool full_rate() const;
    static constexpr unsigned delay = 480, flush = 1024;
private:
    struct Impl;
    std::unique_ptr<Impl> impl_;
};
void configure_core(StreamConfig& config);
}
