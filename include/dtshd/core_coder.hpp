#pragma once
// Adapted Core coder: selectable frame budget; supplied DTSENC source remains untouched.
#include "bitwriter.hpp"
#include "quantize.hpp"
#include <array>

namespace dtsenc {
// ETSI TS 102 114 V1.3.1, Tables 5-4, 5-5 and primary header.
struct CoreCoding {
    unsigned channels, amode, subframes;
    bool lfe;
};
inline void header(BitWriter& b, unsigned source_bits, unsigned rate,
                   unsigned bytes, bool full, CoreCoding c) {
    b.put(0x7ffe8001,32);
    b.put(1,1); b.put(31,5); b.put(0,1); // normal, no deficit, no CRC
    b.put(c.subframes*16-1,7); b.put(bytes-1,14);
    b.put(c.amode,6); b.put(rate==32000?3:rate==44100?8:13,4); b.put(full?24:15,5);
    b.put(0,1); b.put(0,1); b.put(0,1); b.put(0,1); b.put(0,1);
    b.put(0,3); b.put(0,1); b.put(0,1); b.put(c.lfe?2:0,2); b.put(0,1);
    b.put(1,1); b.put(7,4); b.put(0,2); // PR filter, revision 7, copy history
    b.put(source_bits == 24 ? 6 : 0,3);
    b.put(0,1); b.put(0,1); b.put(0,4); // no sum/difference or attenuation
}
using Subbands = std::array<std::array<std::array<double,16>,32>,5>;
struct FrameInput { std::array<Subbands,2> bands{}; std::array<std::array<double,8>,2> lfe{}; };
inline std::vector<uint8_t> encode_frame(const FrameInput& input, unsigned source_bits,
    unsigned rate, unsigned bytes, bool full, CoreCoding c) {
    const unsigned channels=c.channels, count=channels*32, subframes=c.subframes;
    if (channels<1 || channels>5 || subframes<1 || subframes>2 || bytes<96 || bytes>16384)
        throw std::runtime_error("Invalid Core coding configuration");
    BitWriter b;
    header(b,source_bits,rate,bytes,full,c);
    // 5.3.2: 32 active scalar-coded bands per primary channel.
    b.put(subframes-1,4); b.put(channels-1,3);
    for (unsigned ch=0; ch<channels; ++ch) b.put(30,5);
    for (unsigned ch=0; ch<channels; ++ch) b.put(31,5);
    for (unsigned ch=0; ch<channels; ++ch) b.put(0,3);
    for (unsigned ch=0; ch<channels; ++ch) b.put(0,2);
    for (unsigned ch=0; ch<channels; ++ch) b.put(6,3);
    for (unsigned ch=0; ch<channels; ++ch) b.put(6,3);
    for (unsigned a=1; a<=10; ++a)
        for (unsigned ch=0; ch<channels; ++ch)
            b.put(a==1 ? 1 : a<=5 ? 3 : 7, a==1 ? 1 : a<=5 ? 2 : 3);
    unsigned per_subframe=(bytes*8-static_cast<unsigned>(b.position()))/subframes;
    for (unsigned sf=0;sf<subframes;++sf) {
    const auto& bands=input.bands[sf];
    // 5.4.1: two complete subsubframes; no prediction.
    b.put(1,2); b.put(0,3);
    for (unsigned i=0; i<count; ++i) b.put(0,1);
    std::array<std::array<Quantized,13>,160> choices{};
    std::array<unsigned,160> selected{};
    for (unsigned i=0;i<count;++i) {
        choices[i][0]=quantize(bands[i/32][i%32],0);
        for (unsigned j=1;j<13;++j) choices[i][j]=quantize(bands[i/32][i%32],j+4);
    }
    // Each nonzero band adds TMODE (1), scale (7),
    // and 16 signed samples. Greedily reduce actual squared quantization error.
    const unsigned overhead=5+6*count+16+(c.lfe?72:0);
    if (per_subframe<overhead) throw std::runtime_error("Core frame budget too small");
    unsigned budget=per_subframe-overhead;
    for (;;) {
        double best=0; unsigned bi=0,bj=0;
        for (unsigned i=0;i<count;++i) for (unsigned j=selected[i]+1;j<13;++j) {
            const auto& old=choices[i][selected[i]]; const auto& next=choices[i][j];
            unsigned cost=next.cost()-old.cost();
            double benefit=(old.error-next.error)/cost;
            if (cost<=budget && benefit>best) {best=benefit; bi=i; bj=j;}
        }
        if (!best) break;
        budget-=choices[bi][bj].cost()-choices[bi][selected[bi]].cost(); selected[bi]=bj;
    }
    for (unsigned i=0;i<count;++i) {
        auto w=choices[i][selected[i]].width; b.put(w?w+3:0,5);
    }
    // D.5.2 A4: TMODE zero is the one-bit code 0.
    for (unsigned i=0;i<count;++i) if (selected[i]) b.put(0,1);
    for (unsigned i=0;i<count;++i) if (selected[i]) b.put(choices[i][selected[i]].scale,7);
    if (c.lfe) {
        double peak=0; for (double x:input.lfe[sf]) peak=std::max(peak,std::abs(x));
        unsigned scale=0;
        while (scale<124 && tables::scale7[scale]*.035*127<peak) ++scale;
        double delta=tables::scale7[scale]*.035;
        if (delta*127<peak) throw std::runtime_error("LFE quantizer overload");
        for (double x:input.lfe[sf]) b.put(static_cast<uint32_t>(static_cast<int>(std::round(x/delta)))&255,8);
        b.put(scale,8);
    }
    for (unsigned group=0;group<2;++group) for (unsigned i=0;i<count;++i) {
        const auto& q=choices[i][selected[i]];
        if (q.width) for (unsigned t=group*8;t<group*8+8;++t)
            b.put(static_cast<uint32_t>(q.samples[t])&((1u<<q.width)-1),q.width);
    }
    b.put(0xffff,16);
    }
    b.pad_to(bytes);
    return b.bytes();
}
}
