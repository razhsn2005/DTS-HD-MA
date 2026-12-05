#pragma once
#include <cstddef>
#include <cstdint>
#include <span>
#include <vector>

namespace dtshd {
using Bytes = std::vector<uint8_t>;
uint16_t crc16(std::span<const uint8_t> bytes);
class Bits {
public:
    void put(uint32_t value, unsigned width);
    void patch(size_t offset, uint32_t value, unsigned width);
    void align(unsigned bytes = 1);
    void append(std::span<const uint8_t> bytes);
    void checksum(size_t first_byte);
    size_t position() const { return bits_; }
    const Bytes& bytes() const { return data_; }
private:
    Bytes data_;
    size_t bits_ = 0;
};
}
