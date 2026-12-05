#include "dtshd/core.hpp"
#include "dtshd/core_coder.hpp"
#include "analysis.hpp"
#include <stdexcept>
#include <bit>

namespace dtshd {
void configure_core(StreamConfig& c) {
    const auto& a=c.audio;
    const bool layout=a.wave_mask==4 || a.wave_mask==3 || a.wave_mask==11 ||
        a.wave_mask==7 || a.wave_mask==51 || a.wave_mask==263 ||
        a.wave_mask==1543 || a.wave_mask==1551 || a.wave_mask==55 || a.wave_mask==63 ||
        a.wave_mask==1807 || a.wave_mask==1599;
    if (!layout || (a.rate!=32000 && a.rate!=44100 && a.rate!=48000))
        throw std::runtime_error("Core/MA supports named mono through 7.1 layouts at 32000/44100/48000 Hz; other rates require --mode xll");
    c.frame_samples=a.channels>2?1024:512;
    c.segment_samples=256;
    c.reference_ticks=c.frame_samples;
    c.core_present=true;
}
struct CoreEncoder::Impl {
    AudioFormat audio;
    unsigned bytes;
    bool full;
    dtsenc::CoreCoding coding{};
    std::vector<unsigned> order;
    unsigned lfe_index=0;
    std::array<dtsenc::Analysis,5> filters;
    dtsenc::LfeAnalysis lfe_filter;
    explicit Impl(const AudioFormat& a, CoreBitrate rate):audio(a) {
        StreamConfig checked; checked.audio=a; configure_core(checked);
        coding.subframes=checked.frame_samples/512;
        // The complete original presentation remains in XLL. Only the Core
        // analysis receives a 5.1(side) authoring downmix for 6.1/7.1.
        const unsigned core_mask=a.channels>6?1551:a.wave_mask;
        coding.lfe=(core_mask & 8)!=0;
        const unsigned primary_mask=core_mask & ~8u;
        coding.amode=primary_mask==4?0:primary_mask==3?2:primary_mask==7?5:
            primary_mask==263?7:primary_mask==51?8:9;
        // Table 5-4 primary order: C (if present), L, R, surround pair/center.
        for (unsigned bit : {2u,0u,1u,4u,5u,8u,9u,10u})
            if (primary_mask & (1u<<bit)) order.push_back(std::popcount(core_mask & ((1u<<bit)-1)));
        coding.channels=static_cast<unsigned>(order.size());
        lfe_index=std::popcount(core_mask & 7u);
        full=rate==CoreBitrate::Full || (rate==CoreBitrate::Default && a.channels>2);
        const unsigned samples=a.channels>2?1024:512;
        // Table 5-7: RATE is a ceiling/target, not exact frame throughput.
        // Preserve legacy half-rate stereo rounding; full uses whole bytes.
        bytes=full?static_cast<unsigned>(1509750ull*samples/(8ull*a.rate))
                  :768000u*samples/(16u*a.rate)*2;
    }
};
CoreEncoder::CoreEncoder(const AudioFormat& a, CoreBitrate bitrate):impl_(std::make_unique<Impl>(a,bitrate)) {
    StreamConfig c; c.audio=a; configure_core(c);
}
CoreEncoder::~CoreEncoder()=default;
unsigned CoreEncoder::frame_bytes() const { return impl_->bytes; }
bool CoreEncoder::full_rate() const { return impl_->full; }
unsigned CoreEncoder::frame_samples() const { return impl_->audio.channels>2?1024:512; }
Bytes CoreEncoder::encode(std::span<const int32_t> pcm) {
    const auto& a=impl_->audio;
    if (pcm.size()!=size_t(frame_samples())*a.channels) throw std::runtime_error("Wrong Core PCM frame length");
    std::vector<int32_t> downmixed;
    unsigned stride=a.channels;
    if (a.channels>6) {
        // TS 102 114: center-back contribution to both surrounds (clause 6),
        // corresponding rear-to-side routing (7.2), Q15 -3 dB entry 216
        // (Table D.11). Global half gain is our documented headroom policy.
        // Signed rounding is explicit and independent of host floating point.
        auto rounded=[](int64_t v) -> int32_t {
            return static_cast<int32_t>(v<0?-((-v+32768)/65536):(v+32768)/65536);
        };
        downmixed.reserve(size_t(frame_samples())*6);
        for (size_t i=0;i<pcm.size();i+=a.channels) {
            for (unsigned ch=0;ch<4;++ch) downmixed.push_back(rounded(int64_t(pcm[i+ch])*32768));
            const unsigned side=a.channels==7?5:6;
            downmixed.push_back(rounded(int64_t(pcm[i+side])*32768+int64_t(pcm[i+4])*23170));
            downmixed.push_back(rounded(int64_t(pcm[i+side+1])*32768+int64_t(pcm[i+(a.channels==7?4:5)])*23170));
        }
        pcm=downmixed;
        stride=6;
    }
    const auto c=impl_->coding;
    dtsenc::FrameInput input;
    size_t pos=0;
    for (unsigned sf=0;sf<c.subframes;++sf) {
        std::array<double,64> lfe_pcm{};
        for (unsigned t=0;t<16;++t) {
            std::array<std::array<double,32>,5> block{};
            for (unsigned j=0;j<32;++j) {
                const double scale=a.encoded_bits==16?256.0:1.0;
                for (unsigned ch=0;ch<c.channels;++ch)
                    block[ch][j]=pcm[pos+impl_->order[ch]]*scale;
                if (c.lfe) lfe_pcm[(t%2)*32+j]=pcm[pos+impl_->lfe_index]*scale;
                pos+=stride;
            }
            if (c.lfe && t%2) input.lfe[sf][t/2]=impl_->lfe_filter.process(lfe_pcm);
            for (unsigned ch=0;ch<c.channels;++ch) {
                auto sub=impl_->filters[ch].process(block[ch]);
                for (unsigned n=0;n<32;++n) input.bands[sf][ch][n][t]=sub[n];
            }
        }
    }
    return dtsenc::encode_frame(input,a.encoded_bits,a.rate,impl_->bytes,impl_->full,c);
}
}
