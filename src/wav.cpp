#include "dtshd/wav.hpp"
#include <array>
#include <bit>
#include <cmath>
#include <cstring>
#include <limits>
#include <stdexcept>

namespace dtshd {
namespace {
uint32_t u32(const uint8_t* p) {
    return uint32_t(p[0]) | uint32_t(p[1]) << 8 | uint32_t(p[2]) << 16 | uint32_t(p[3]) << 24;
}
unsigned u16(const uint8_t* p) { return p[0] | unsigned(p[1]) << 8; }
uint64_t u64(const uint8_t* p) { return u32(p) | uint64_t(u32(p+4)) << 32; }
void exact(std::istream& f, uint8_t* p, size_t count) {
    if (!f.read(reinterpret_cast<char*>(p), static_cast<std::streamsize>(count)))
        throw std::runtime_error("Truncated WAV");
}
}
WaveReader::WaveReader(const std::filesystem::path& path) : file_(path, std::ios::binary) {
    if (!file_) throw std::runtime_error("Cannot open input WAV");
    auto length = std::filesystem::file_size(path);
    std::array<uint8_t,12> header{};
    exact(file_, header.data(), header.size());
    const bool rf64 = !std::memcmp(header.data(), "RF64", 4);
    if ((!rf64 && std::memcmp(header.data(), "RIFF", 4)) || std::memcmp(header.data()+8, "WAVE", 4))
        throw std::runtime_error("Only little-endian RIFF/RF64 WAVE is supported");
    uint64_t limit = uint64_t(u32(header.data()+4)) + 8;
    uint64_t start = 12, large_data = 0, declared_samples = 0;
    if (rf64) {
        std::array<uint8_t,36> ds{};
        exact(file_, ds.data(), ds.size());
        if (u32(header.data()+4)!=0xffffffffu || std::memcmp(ds.data(),"ds64",4) ||
            u32(ds.data()+4)!=28 || u64(ds.data()+8)!=length-8 || u32(ds.data()+32)!=0)
            throw std::runtime_error("RF64 requires first ds64 chunk with no extra size-table entries and exact file length");
        large_data=u64(ds.data()+16); declared_samples=u64(ds.data()+24);
        limit=length; start=48;
    }
    if (limit < 12 || limit > length) throw std::runtime_error("Invalid RIFF size");
    bool have_fmt = false, have_data = false;
    uint64_t data_pos = 0, data_size = 0;
    for (uint64_t pos = start; pos < limit;) {
        if (limit - pos < 8) throw std::runtime_error("Incomplete WAV chunk header");
        file_.seekg(static_cast<std::streamoff>(pos));
        std::array<uint8_t,8> chunk{};
        exact(file_,chunk.data(),chunk.size());
        uint64_t size = u32(chunk.data()+4);
        if (rf64 && !std::memcmp(chunk.data(),"data",4) && size==0xffffffffu) size=large_data;
        if (size > limit-pos-8 || (size&1) > limit-pos-8-size)
            throw std::runtime_error("WAV chunk exceeds RIFF boundary");
        uint64_t next = pos + 8 + size + (size & 1);
        if (next > limit) throw std::runtime_error("WAV chunk exceeds RIFF boundary");
        if (!std::memcmp(chunk.data(),"fmt ",4)) {
            if (have_fmt || size < 16) throw std::runtime_error("Invalid/duplicate WAV fmt chunk");
            have_fmt = true;
            std::array<uint8_t,40> fmt{};
            exact(file_,fmt.data(),static_cast<size_t>(std::min<uint64_t>(size,40)));
            unsigned tag = u16(fmt.data());
            format_.channels = u16(fmt.data()+2);
            format_.rate = u32(fmt.data()+4);
            block_align_ = u16(fmt.data()+12);
            format_.input_bits = format_.valid_bits = u16(fmt.data()+14);
            if (tag == 0xfffe) {
                if (size < 40 || u16(fmt.data()+16) < 22 || uint64_t(u16(fmt.data()+16))+18 > size)
                    throw std::runtime_error("Invalid WAVEFORMATEXTENSIBLE size");
                constexpr std::array<uint8_t,12> guid_tail{0,0,16,0,128,0,0,170,0,56,155,113};
                if (std::memcmp(fmt.data()+28,guid_tail.data(),12))
                    throw std::runtime_error("Unsupported WAV subformat GUID");
                tag = u32(fmt.data()+24);
                format_.valid_bits = u16(fmt.data()+18);
                format_.wave_mask = u32(fmt.data()+20);
            }
            format_.floating = tag == 3;
            if ((tag != 1 && tag != 3) || (format_.floating && format_.input_bits != 32) ||
                (!format_.floating && format_.input_bits != 16 && format_.input_bits != 24 && format_.input_bits != 32))
                throw std::runtime_error("Supported WAV types: PCM16, PCM24, exact 24-in-32 subset, float32");
            if (!format_.valid_bits || format_.valid_bits > format_.input_bits ||
                (format_.valid_bits != format_.input_bits && !(format_.input_bits == 32 && format_.valid_bits == 24 && !format_.floating)))
                throw std::runtime_error("Unsupported WAV valid-bit count");
            if (format_.channels < 1 || format_.channels > 8 ||
                block_align_ != format_.channels * (format_.input_bits / 8) ||
                uint64_t(format_.rate)*block_align_ != u32(fmt.data()+8))
                throw std::runtime_error("Invalid WAV channel count, block alignment or byte rate");
            format_.encoded_bits = format_.input_bits == 16 ? 16 : 24;
        } else if (!std::memcmp(chunk.data(),"data",4)) {
            if (have_data) throw std::runtime_error("Multiple WAV data chunks are unsupported");
            have_data = true; data_pos = pos + 8; data_size = size;
        }
        pos = next;
    }
    if (!have_fmt || !have_data || !data_size || data_size % block_align_)
        throw std::runtime_error("Missing, empty or unaligned WAV data");
    remaining_ = format_.samples = data_size / block_align_;
    if (rf64 && declared_samples && declared_samples!=format_.samples)
        throw std::runtime_error("RF64 sample count mismatch");
    file_.seekg(static_cast<std::streamoff>(data_pos));
}
std::vector<int32_t> WaveReader::read(unsigned frames) {
    auto count = static_cast<size_t>(std::min<uint64_t>(frames,remaining_));
    std::vector<uint8_t> bytes(count * block_align_);
    exact(file_,bytes.data(),bytes.size());
    std::vector<int32_t> out(count * format_.channels);
    unsigned step = format_.input_bits / 8;
    for (size_t i=0; i<out.size(); ++i) {
        auto p = bytes.data() + i * step;
        if (format_.floating) {
            double x = std::bit_cast<float>(u32(p));
            if (!std::isfinite(x) || x < -1 || x > 1)
                throw std::runtime_error("Float WAV samples must be finite and in [-1,1]");
            auto y = static_cast<int64_t>(std::round(x * 8388608.0));
            out[i] = static_cast<int32_t>(std::min<int64_t>(8388607,y));
        } else if (step == 2) {
            unsigned v = u16(p);
            out[i] = static_cast<int32_t>(v) - ((v & 0x8000) ? 65536 : 0);
        } else if (step == 3) {
            int32_t v = p[0] | int32_t(p[1]) << 8 | int32_t(p[2]) << 16;
            out[i] = v - ((v & 0x800000) ? 16777216 : 0);
        } else {
            uint32_t v = u32(p);
            if (v & 255) throw std::runtime_error("Full-range PCM32 is unsupported: nonzero low 8 bits; refusing precision loss");
            out[i] = std::bit_cast<int32_t>(v) / 256;
        }
    }
    remaining_ -= count;
    return out;
}
}
