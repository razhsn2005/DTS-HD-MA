#include "dtshd/matroska.hpp"
#include <algorithm>
#include <bit>
#include <limits>
#include <stdexcept>
#include <string_view>

namespace dtshd {
namespace {
Bytes be(uint64_t value, unsigned width) {
    Bytes b(width);
    for (unsigned i=0;i<width;++i) b[width-1-i]=static_cast<uint8_t>(value>>(8*i));
    return b;
}
void append(Bytes& to, std::span<const uint8_t> from) { to.insert(to.end(),from.begin(),from.end()); }
Bytes size_vint(uint64_t value, unsigned width=0) {
    if (!width) for (width=1;width<8 && value>=((uint64_t(1)<<(7*width))-1);++width) {}
    if (width>8 || value>=((uint64_t(1)<<(7*width))-1)) throw std::runtime_error("Matroska element too large");
    return be((uint64_t(1)<<(7*width))|value,width);
}
Bytes element(uint32_t id, std::span<const uint8_t> payload) {
    auto b=be(id,(std::bit_width(id)+7)/8);
    append(b,size_vint(payload.size())); append(b,payload); return b;
}
Bytes uint_element(uint32_t id, uint64_t value) {
    return element(id,be(value,std::max(1u,(static_cast<unsigned>(std::bit_width(value))+7)/8)));
}
Bytes text_element(uint32_t id, std::string_view text) {
    return element(id,{reinterpret_cast<const uint8_t*>(text.data()),text.size()});
}
Bytes float_element(uint32_t id, double value) { return element(id,be(std::bit_cast<uint64_t>(value),8)); }
Bytes join(std::initializer_list<Bytes> elements) {
    Bytes b; for (const auto& e:elements) append(b,e); return b;
}
}
uint64_t MatroskaWriter::ns(uint64_t count) const {
    constexpr uint64_t billion=1000000000;
    if (count/rate_ > (uint64_t(INT64_MAX)-billion)/billion)
        throw std::runtime_error("Audio duration exceeds Matroska timestamp range");
    return (count/rate_)*billion+((count%rate_)*billion+rate_/2)/rate_;
}
void MatroskaWriter::write(std::span<const uint8_t> b) {
    out_.write(reinterpret_cast<const char*>(b.data()),static_cast<std::streamsize>(b.size()));
    if (!out_) throw std::runtime_error("Matroska write failed");
}
MatroskaWriter::MatroskaWriter(std::ostream& out,const StreamConfig& c,uint64_t samples,
    unsigned delay,uint64_t frames):out_(out),rate_(c.audio.rate),frame_samples_(c.frame_samples),
    samples_(samples),delay_(delay),frames_(frames) {
    if (!rate_ || !samples_ || delay_>=uint64_t(frame_samples_)*2 || !frames_ ||
        samples_>UINT64_MAX-delay_ || frames_>UINT64_MAX/frame_samples_ ||
        samples_+delay_>frames_*frame_samples_) throw std::runtime_error("Invalid gapless timeline");
    (void)ns(frames_*frame_samples_);
    write(element(0x1a45dfa3,join({uint_element(0x4286,1),uint_element(0x42f7,1),
        uint_element(0x42f2,4),uint_element(0x42f3,8),text_element(0x4282,"matroska"),
        uint_element(0x4287,4),uint_element(0x4285,2)})));
    write(be(0x18538067,4)); segment_size_pos_=out_.tellp();
    write(be(0x01ffffffffffffffULL,8)); segment_start_=out_.tellp();
    write(element(0x1549a966,join({uint_element(0x2ad7b1,1),float_element(0x4489,double(samples_)*1e9/rate_),
        text_element(0x4d80,"dtshdmaenc 0.5.0"),text_element(0x5741,"dtshdmaenc 0.5.0")})));
    auto audio=element(0xe1,join({float_element(0xb5,rate_),uint_element(0x9f,c.audio.channels),
        uint_element(0x6264,c.audio.encoded_bits)}));
    write(element(0x1654ae6b,element(0xae,join({uint_element(0xd7,1),uint_element(0x73c5,1),
        uint_element(0x83,2),uint_element(0x9c,0),
        text_element(0x86,c.core_present?"A_DTS":"A_DTS/LOSSLESS"),uint_element(0x56aa,ns(delay_)),
        // XLL frames are self-contained. Core filter warmup gets two full frames.
        uint_element(0x56bb,c.core_present?ns(2*frame_samples_):0),audio}))));
}
void MatroskaWriter::frame(uint64_t index,std::span<const uint8_t> encoded) {
    if (index!=written_ || index>=frames_) throw std::runtime_error("Invalid Matroska frame order");
    const uint64_t start=index*frame_samples_,end=start+frame_samples_,valid_end=delay_+samples_;
    const uint64_t discard=end>valid_end?std::min<uint64_t>(frame_samples_,end-valid_end):0;
    Bytes block{0x81,0,0,0}; append(block,encoded); // Track 1, relative timestamp 0, no lacing.
    auto group=join({element(0xa1,block),uint_element(0x9b,ns(end)-ns(start))});
    if (discard) append(group,element(0x75a2,be(ns(discard),8))); // Positive signed nanoseconds.
    write(element(0x1f43b675,join({uint_element(0xe7,ns(start)),element(0xa0,group)})));
    ++written_;
}
void MatroskaWriter::finish() {
    if (written_!=frames_) throw std::runtime_error("Incomplete Matroska timeline");
    auto end=out_.tellp();
    if (end<segment_start_) throw std::runtime_error("Matroska position error");
    out_.seekp(segment_size_pos_); write(size_vint(static_cast<uint64_t>(end-segment_start_),8));
    out_.seekp(end);
    if (!out_) throw std::runtime_error("Matroska finalization failed");
}
}
