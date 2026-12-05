#pragma once
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <vector>

namespace dtshd {
struct AudioFormat {
    uint32_t rate = 0, wave_mask = 0;
    unsigned channels = 0, input_bits = 0, valid_bits = 0, encoded_bits = 0;
    bool floating = false;
    uint64_t samples = 0;
};
class WaveReader {
public:
    explicit WaveReader(const std::filesystem::path& path);
    const AudioFormat& format() const { return format_; }
    // Returns interleaved integer samples at encoded_bits precision.
    std::vector<int32_t> read(unsigned frames);
private:
    std::ifstream file_;
    AudioFormat format_;
    uint64_t remaining_ = 0;
    unsigned block_align_ = 0;
};
}
