#pragma once
#include "output.hpp"
#include "progress.hpp"
#include <array>
#include <vector>
#include <iostream>
#include <span>
// Adapted from the supplied DTSENC file; originals remain unchanged.
namespace dtshd {
struct ReadBits {
    std::span<const uint8_t> data; size_t pos=0;
    unsigned get(unsigned n) {
        if(n>32 || pos+n>data.size()*8) throw std::runtime_error("truncated header");
        unsigned v=0; while(n--) {v=v*2+((data[pos/8]>>(7-pos%8))&1); ++pos;} return v;
    }
};
inline void extract_core(const std::filesystem::path& source,const std::filesystem::path& dest,ProgressOptions options={}) {
    std::ifstream in(source,std::ios::binary);
    if(!in) throw std::runtime_error("cannot open elementary stream");
    uint64_t size=std::filesystem::file_size(source),off=0,count=0,total=0,samples=0,extensions=0;
    unsigned rate=0,mode=0,lfe=0; int previous=-1;
    Output output(dest);
    Progress progress(options,"extract",source.string(),dest.string(),size);
    auto read=[&](uint64_t at,size_t n) {
        if(at>size || n>size-at) throw std::runtime_error("truncated frame at byte "+std::to_string(at));
        std::vector<uint8_t> v(n); in.seekg(at); in.read(reinterpret_cast<char*>(v.data()),n);
        if(!in) throw std::runtime_error("input read failed");
        return v;
    };
    while(off<size) {
        if(cancelled.load()) throw std::runtime_error("cancelled");
        auto prefix=read(off,4); ReadBits sync{prefix}; unsigned word=sync.get(32);
        if(word==0x7ffe8001 || word==0xfe7f0180) {
            auto h=read(off,16); bool little=word==0xfe7f0180;
            if(little) for(size_t i=0;i<h.size();i+=2) std::swap(h[i],h[i+1]);
            ReadBits b{h}; b.get(32); unsigned normal=b.get(1),deficit=b.get(5),crc=b.get(1);
            unsigned blocks=b.get(7)+1,bytes=b.get(14)+1,m=b.get(6);
            constexpr unsigned rates[]={0,8000,16000,32000,0,0,11025,22050,44100,0,0,12000,24000,48000,0,0};
            unsigned r=rates[b.get(4)],br=b.get(5),reserved=b.get(1);
            b.get(4); b.get(3); b.get(1); b.get(1); unsigned lf=b.get(2); b.get(1);
            if(crc) b.get(16);
            b.get(1); unsigned version=b.get(4); b.get(2); unsigned pcm=b.get(3);
            if(!normal || deficit!=31 || (blocks!=8 && blocks!=16 && blocks!=32 && blocks!=64 && blocks!=128) ||
                bytes<96 || m>9 || !r || reserved || lf==3 || version>7 || pcm==4 || pcm==7 || (br>24 && br!=29))
                throw std::runtime_error("invalid or unsupported Core header at byte "+std::to_string(off));
            if(count && (r!=rate || m!=mode || lf!=lfe)) throw std::runtime_error("changing Core configuration unsupported");
            rate=r; mode=m; lfe=lf;
            size_t stored=little?((bytes+1)&~1u):bytes;
            auto frame=read(off,stored);
            output.stream().write(reinterpret_cast<const char*>(frame.data()),frame.size());
            if(!output.stream()) throw std::runtime_error("Core output write failed");
            off+=stored; total+=stored; samples+=blocks*32; ++count; previous=-1;
        } else if(word==0x64582025) {
            if(!count) throw std::runtime_error("extension-only stream: no independently extractable leading Core");
            auto h=read(off,10); ReadBits b{h}; b.get(32); b.get(8); unsigned index=b.get(2),wide=b.get(1);
            unsigned header=b.get(wide?12:8)+1,frame=b.get(wide?20:16)+1;
            if(header<12 || frame<header || frame>size-off || static_cast<int>(index)<=previous)
                throw std::runtime_error("invalid extension length/order at byte "+std::to_string(off));
            h=read(off,header);
            unsigned crc=0xffff;
            for(size_t i=5;i<h.size();++i) {crc^=unsigned(h[i])<<8; for(unsigned j=0;j<8;++j) crc=((crc<<1)^((crc&0x8000)?0x1021:0))&65535;}
            if(crc) throw std::runtime_error("extension header CRC mismatch");
            previous=index; off+=frame; ++extensions;
        } else {
            // Section 7.4 / Figure 7-5 permits system-layer DWORD padding.
            unsigned padding=static_cast<unsigned>((4-off%4)%4);
            if(padding && count && std::all_of(prefix.begin(),prefix.begin()+padding,[](uint8_t v){return v==0;})) {
                auto next=read(off+padding,4); ReadBits n{next};
                if(n.get(32)==0x64582025) {off+=padding; continue;}
            }
            throw std::runtime_error("unsupported packing/container or invalid sync at byte "+std::to_string(off));
        }
        progress.update(off,count,total,samples);
    }
    if(!count) throw std::runtime_error("no Core frames found");
    output.finish();
    progress.set_audio(rate,0,samples);
    progress.update(off,count,total,samples); progress.finish();
    constexpr unsigned channels[]={1,2,2,2,2,3,3,4,4,5};
    std::cout<<"Input: "<<(extensions?"raw Core + DTS-HD extensions":"raw DTS Core")<<"; Core frames: "<<count
             <<"; "<<rate<<" Hz; "<<channels[mode]+(lfe!=0)<<" channels (AMODE "<<mode<<", LFE "<<lfe
             <<"); measured bitrate: "<<static_cast<uint64_t>(total*8.0*rate/samples)<<" bit/s; "<<total
             <<" bytes; Core bytes copied exactly (no decoding/re-encoding).\n";
}
}
