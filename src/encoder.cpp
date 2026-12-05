#include "dtshd/encoder.hpp"
#include <algorithm>
#include <array>
#include <bit>
#include <limits>
#include <stdexcept>

namespace dtshd {
uint32_t layout_mask(const std::string& name) {
    for (auto [n,m] : {std::pair{"mono",4u},{"stereo",3u},{"2.1",11u},{"3.0",7u},
        {"quad",51u},{"4.0",263u},{"5.0(side)",1543u},{"5.1(side)",1551u},
        {"5.0",55u},{"5.1",63u},{"6.1",1807u},{"7.1",1599u}})
        if (name == n) return m;
    throw std::runtime_error("Unknown layout; use --help for accepted names");
}
StreamConfig configure(AudioFormat audio, const std::string& layout) {
    if (!layout.empty()) {
        auto mask = layout_mask(layout);
        if (audio.wave_mask && audio.wave_mask != mask)
            throw std::runtime_error("--layout conflicts with WAV speaker mask");
        audio.wave_mask = mask;
    }
    if (!audio.wave_mask) {
        if (audio.channels > 2) throw std::runtime_error("Multichannel WAV needs an explicit mask or --layout (WAVE speaker order)");
        audio.wave_mask = audio.channels == 1 ? 4 : 3;
    }
    if (std::popcount(audio.wave_mask) != static_cast<int>(audio.channels))
        throw std::runtime_error("WAV channel mask/count mismatch");
    // Restrict to conventional named layouts; EXSS pair masks cannot describe half a pair.
    bool supported = false;
    for (uint32_t m : {4u,3u,11u,7u,51u,263u,1543u,1551u,55u,63u,1807u,1599u})
        supported |= audio.wave_mask == m;
    if (!supported) throw std::runtime_error("Unsupported speaker configuration");
    StreamConfig c;
    c.audio = audio;
    constexpr std::array<unsigned,16> rates{8000,16000,32000,64000,128000,22050,44100,88200,176400,352800,12000,24000,48000,96000,192000,384000};
    auto rate = std::find(rates.begin(),rates.end(),audio.rate);
    if (rate == rates.end() || audio.rate > 96000)
        throw std::runtime_error("Unsupported sample rate: implemented single-band XLL supports listed rates through 96000 Hz; no resampling");
    c.rate_index = static_cast<unsigned>(rate-rates.begin());
    const unsigned clock = c.rate_index <= 3 ? 32000 : c.rate_index <= 7 ? 44100 : 48000;
    c.clock_code = clock == 32000 ? 0 : clock == 44100 ? 1 : 2;
    c.frame_samples = audio.rate * 512 / clock;
    c.segment_samples = std::min(c.frame_samples,256u);
    // Map individual WAVE speakers to XLL Table 6-22 order.
    // WAVE: FL, FR, FC, LFE, BL, BR, BC, SL, SR.
    constexpr std::array<std::pair<unsigned,unsigned>,9> mapping{{
        {2,0},{0,1},{1,2},{9,3},{10,4},{3,5},{8,6},{4,7},{5,8}}};
    for (auto [wave,xll] : mapping) {
        if (audio.wave_mask & (1u << wave)) {
            c.xll_mask |= 1u << xll;
            c.input_channel.push_back(static_cast<unsigned>(std::popcount(audio.wave_mask & ((1u<<wave)-1))));
        }
    }
    // EXSS Table 7-10 paired speaker mask, distinct from XLL's per-speaker mask.
    if (audio.wave_mask & 4) c.exss_mask |= 1;
    if (audio.wave_mask & 3) c.exss_mask |= 2;
    if (audio.wave_mask & 1536) c.exss_mask |= 4;
    if (audio.wave_mask & 8) c.exss_mask |= 8;
    if (audio.wave_mask & 256) c.exss_mask |= 16;
    if (audio.wave_mask & 48) c.exss_mask |= 64;
    return c;
}
namespace {
uint32_t folded(int32_t x) { return x < 0 ? static_cast<uint32_t>(-int64_t(x)*2-1) : static_cast<uint32_t>(x)*2; }
struct Coding { bool rice = false; unsigned parameter = 0; uint64_t cost = 0; };
Coding choose(std::span<const int32_t> values, unsigned abits, const std::string& mode) {
    unsigned width = 0;
    for (int32_t x : values) width = std::max(width,static_cast<unsigned>(std::bit_width(folded(x))));
    if (width == 1) width = 2; // Linear width 1 has no code: allocation zero means all zeros.
    Coding best{false,width == 0 ? 0 : width-1,std::numeric_limits<uint64_t>::max()};
    if (mode != "rice" && best.parameter < (1u << abits)) best.cost = uint64_t(width)*values.size()+1;
    if (mode != "linear") {
        // Exact Rice cost, including the hybrid-disable flag. No heuristic affects reconstruction.
        for (unsigned k=0; k<std::min(32u,1u<<abits); ++k) {
            uint64_t cost = 2 + values.size() * (k+1);
            for (int32_t x : values) cost += folded(x) >> k;
            if (cost < best.cost) best = {true,k,cost};
        }
    }
    return best;
}
struct ChannelPlan { unsigned order = 0; std::vector<int32_t> residual; std::vector<Coding> coding; uint64_t cost = UINT64_MAX; };
ChannelPlan plan(std::vector<int32_t> pcm, unsigned segsize, unsigned abits, const EncodeOptions& opt) {
    ChannelPlan best;
    // Successive differences invert clause 8.4.2. History resets only at frame start.
    for (unsigned order=0; order<=3; ++order) {
        if (opt.predictor < 0 || order == static_cast<unsigned>(opt.predictor)) {
            ChannelPlan candidate;
            candidate.order = order; candidate.cost = 0;
            for (size_t pos=0; pos<pcm.size(); pos+=segsize) {
                auto code = choose(std::span(pcm).subspan(pos,segsize),abits,opt.entropy);
                candidate.coding.push_back(code);
                if (code.cost == UINT64_MAX) { candidate.cost = UINT64_MAX; break; }
                candidate.cost += code.cost;
            }
            if (candidate.cost < best.cost) {
                candidate.residual = pcm;
                best = std::move(candidate);
            }
        }
        for (size_t n=pcm.size()-1; n>0; --n) {
            int64_t v = int64_t(pcm[n]) - pcm[n-1];
            if (v < INT32_MIN || v > INT32_MAX) throw std::runtime_error("Prediction range overflow");
            pcm[n] = static_cast<int32_t>(v);
        }
    }
    if (best.cost == UINT64_MAX) throw std::runtime_error("Requested predictor exceeds linear allocation width; use --entropy auto or rice");
    return best;
}
void emit(Bits& b, int32_t sample, Coding code) {
    uint32_t v = folded(sample);
    if (code.rice) {
        uint32_t q = v >> code.parameter;
        while (q >= 32) { b.put(0,32); q -= 32; }
        b.put(0,q); b.put(1,1);
        b.put(v & (code.parameter ? (uint32_t(1) << code.parameter)-1 : 0),code.parameter);
    } else if (code.parameter) b.put(v,code.parameter+1);
}
Bytes xll(const StreamConfig& c, std::span<const int32_t> pcm, const EncodeOptions& opt, EncodeStats& stats) {
    const unsigned channels = c.audio.channels, depth = c.audio.encoded_bits;
    const unsigned abits = depth > 16 ? 5 : 4;
    const unsigned segments = c.frame_samples / c.segment_samples;
    std::vector<ChannelPlan> plans;
    for (unsigned ch=0; ch<channels; ++ch) {
        std::vector<int32_t> samples(c.frame_samples);
        for (unsigned n=0; n<c.frame_samples; ++n) samples[n] = pcm[n*channels+c.input_channel[ch]];
        plans.push_back(plan(std::move(samples),c.segment_samples,abits,opt));
        ++stats.orders[plans.back().order];
    }
    std::vector<Bytes> data;
    for (unsigned seg=0; seg<segments; ++seg) {
        Bits b;
        if (seg) b.put(0,1); // Explicit parameters; no previous-segment reuse.
        b.put(0,1); // Distinct channel parameters.
        for (auto& p : plans) {
            b.put(p.coding[seg].rice,1);
            if (p.coding[seg].rice) { b.put(0,1); ++stats.rice_segments; }
            else ++stats.linear_segments;
        }
        for (auto& p : plans) {
            if (!seg) b.put(0,abits); // Required Part-A parameter even with adaptive order zero.
            b.put(p.coding[seg].parameter,abits);
        }
        for (auto& p : plans)
            for (unsigned n=0; n<c.segment_samples; ++n)
                emit(b,p.residual[seg*c.segment_samples+n],p.coding[seg]);
        b.align(); b.checksum(0); // nBandDataCRCEn=1, MSB0 protected.
        data.push_back(b.bytes());
    }
    Bits sub;
    sub.put(0,10); sub.put(channels-1,4); sub.put((1u<<channels)-1,channels);
    sub.put(depth-1,5); sub.put(depth-1,5); sub.put(c.rate_index,4);
    sub.put(0,2); sub.put(0,2); // No sample-rate modifier or replacement.
    sub.put(1,1); sub.put(0,1); sub.put(1,1); // Primary, no downmix, hierarchy.
    sub.put(1,1); sub.put(c.xll_mask,16);
    sub.put(0,1); // No pairwise decorrelation.
    for (unsigned ch=0; ch<channels; ++ch) sub.put(0,4); // Adaptive order zero.
    for (auto& p : plans) sub.put(p.order,2);
    sub.align(); sub.patch(0,static_cast<uint32_t>(sub.bytes().size()+2-1),10); sub.checksum(0);
    Bits navi;
    for (auto& d : data) navi.put(static_cast<uint32_t>(d.size()-1),16);
    navi.align(); navi.checksum(0);
    Bits h;
    h.put(0x41a29547,32); h.put(0,4); // XLL version 1.
    const size_t hsize_pos = h.position(); h.put(0,8);
    h.put(19,5); const size_t fsize_pos=h.position(); h.put(0,20);
    h.put(0,4); h.put(std::countr_zero(segments),4); h.put(std::countr_zero(c.segment_samples),4);
    h.put(15,5); h.put(1,2); h.put(0,1); h.put(15,5); // NAVI width16, CRC, no split, mask16.
    h.align();
    size_t header_size=h.bytes().size()+2;
    size_t total=header_size+sub.bytes().size()+navi.bytes().size();
    for (auto& d : data) total+=d.size();
    total=(total+3)&~size_t(3);
    h.patch(hsize_pos,static_cast<uint32_t>(header_size-1),8);
    h.patch(fsize_pos,static_cast<uint32_t>(total-1),20); h.checksum(4);
    h.append(sub.bytes()); h.append(navi.bytes());
    for (auto& d : data) h.append(d);
    h.align(4);
    return h.bytes();
}
Bytes exss(const StreamConfig& c, std::span<const uint8_t> payload) {
    Bits d;
    d.put(0,9); d.put(0,3); // Descriptor size and asset index.
    d.put(0,1); d.put(0,1); d.put(0,1); // No text/type/language.
    d.put(c.audio.encoded_bits-1,5); d.put(c.rate_index,4); d.put(c.audio.channels-1,8);
    d.put(1,1); // Direct speaker feeds.
    if (c.audio.channels>2) d.put(0,1);
    if (c.audio.channels>6) d.put(0,1);
    d.put(1,1); d.put(3,2); d.put(c.exss_mask,16); d.put(0,3); // Mask, no remap.
    d.put(0,1); d.put(0,1); // No DRC or dialnorm.
    d.put(c.core_present ? 0 : 1,2); // Clause 7.4.2.3: components or XLL-only.
    if (c.core_present) d.put(0x201,12); // External Core (0x001) + XLL (0x200), Table 7-15.
    d.put(static_cast<uint32_t>(payload.size()-1),16); d.put(1,1); // XLL sync present.
    d.put(0,4); d.put(0,5); d.put(0,1); d.put(0,16); // No PBR buffer/delay/offset.
    d.put(0,3); d.put(0,1); // Stable stream ID, primary decoder.
    d.align(); d.patch(0,static_cast<uint32_t>(d.bytes().size()-1),9);
    Bits h;
    h.put(0x64582025,32); h.put(0,8); h.put(0,2); h.put(0,1);
    const size_t hpos=h.position(); h.put(0,8);
    const size_t fpos=h.position(); h.put(0,16);
    h.put(1,1); h.put(c.clock_code,2); h.put(c.reference_ticks/512-1,3); h.put(0,1);
    h.put(0,3); h.put(0,3); h.put(1,1); h.put(1,8); h.put(0,1); // One active asset/presentation, no mixing.
    h.put(static_cast<uint32_t>(payload.size()-1),16);
    for (auto byte : d.bytes()) h.put(byte,8); // Descriptor starts on a bit boundary.
    h.put(c.core_present,1);
    if (c.core_present) { h.put(0,2); h.put(0,3); } // Core substream, asset 0; clause 7.4.1.
    h.align();
    while ((h.bytes().size()+2)%4) h.put(0,8); // XLL and EXSS sync DWORD alignment.
    const auto size = static_cast<uint32_t>(h.bytes().size()+2);
    h.patch(hpos,size-1,8); h.patch(fpos,size+static_cast<uint32_t>(payload.size())-1,16);
    h.checksum(5); h.append(payload);
    return h.bytes();
}
}
Bytes encode_frame(const StreamConfig& c, std::span<const int32_t> pcm, const EncodeOptions& options, EncodeStats& stats) {
    if (pcm.size() != size_t(c.frame_samples)*c.audio.channels) throw std::runtime_error("Wrong PCM frame length");
    return exss(c,xll(c,pcm,options,stats));
}
}
