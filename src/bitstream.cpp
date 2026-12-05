#include "dtshd/bitstream.hpp"
#include <algorithm>
#include <array>
#include <stdexcept>

namespace dtshd {
// ETSI TS 102 114 V1.3.1 Annex B. MSB first, no final XOR.
uint16_t crc16(std::span<const uint8_t> bytes) {
    static constexpr auto table = [] {
        std::array<uint16_t,256> values{};
        for (unsigned i=0; i<values.size(); ++i) {
            uint16_t r=static_cast<uint16_t>(i<<8);
            for (unsigned bit=0; bit<8; ++bit)
                r=static_cast<uint16_t>((r<<1)^((r&0x8000)?0x1021:0));
            values[i]=r;
        }
        return values;
    }();
    uint16_t crc = 0xffff;
    for (auto byte : bytes)
        crc=static_cast<uint16_t>((crc<<8)^table[(crc>>8)^byte]);
    return crc;
}
void Bits::put(uint32_t value, unsigned width) {
    if (width > 32 || (width < 32 && (value >> width)))
        throw std::runtime_error("Bit field overflow");
    while (width) {
        if (!(bits_ % 8)) data_.push_back(0);
        const auto available=8-static_cast<unsigned>(bits_%8);
        const auto take=std::min(available,width);
        data_.back() |= static_cast<uint8_t>(((value>>(width-take))&((1u<<take)-1))<<(available-take));
        bits_+=take;
        width-=take;
    }
}
void Bits::patch(size_t offset, uint32_t value, unsigned width) {
    if (width > 32 || offset > bits_ || width > bits_ - offset ||
        (width < 32 && (value >> width))) throw std::runtime_error("Invalid bit patch");
    for (unsigned i = 0; i < width; ++i) {
        const auto pos = offset + i;
        const auto mask = static_cast<uint8_t>(1u << (7 - pos % 8));
        data_[pos / 8] &= static_cast<uint8_t>(~mask);
        if ((value >> (width - 1 - i)) & 1) data_[pos / 8] |= mask;
    }
}
void Bits::align(unsigned bytes) {
    if (!bytes) throw std::runtime_error("Zero alignment");
    while (bits_ % (bytes * 8)) put(0, 1);
}
void Bits::append(std::span<const uint8_t> bytes) {
    if (bits_ % 8) throw std::runtime_error("Unaligned byte append");
    data_.insert(data_.end(), bytes.begin(), bytes.end());
    bits_ += bytes.size() * 8;
}
void Bits::checksum(size_t first_byte) {
    if (bits_ % 8 || first_byte > data_.size()) throw std::runtime_error("Invalid CRC span");
    put(crc16(std::span(data_).subspan(first_byte)), 16);
}
}
