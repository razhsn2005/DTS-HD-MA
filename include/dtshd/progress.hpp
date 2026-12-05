#pragma once
#include <windows.h>
#include <atomic>
#include <chrono>
#include <iomanip>
#include <iostream>
#include <sstream>
#include <algorithm>
#include <string>
// Adapted UI from supplied DTSENC; timing is explicit for both Core and XLL.
namespace dtshd {
inline std::atomic<bool> cancelled{false};
inline BOOL WINAPI interrupt_handler(DWORD type) {
    if(type==CTRL_C_EVENT || type==CTRL_BREAK_EVENT) {cancelled.store(true); return TRUE;}
    return FALSE;
}
struct ProgressOptions { bool disabled=false,stats=false,json=false; unsigned interval=250; };
class Progress {
    using Clock=std::chrono::steady_clock;
    Clock::time_point start_=Clock::now(),last_=start_;
    ProgressOptions opt_; bool terminal_=false,shown_=false;
    std::string operation_,input_,output_;
    uint64_t current_=0,total_=0,frames_=0,bytes_=0,samples_=0,input_samples_=0;
    unsigned delay_=0,rate_=0,channels_=0; size_t width_=0;
    double elapsed() const {return std::chrono::duration<double>(Clock::now()-start_).count();}
    static std::string duration(double s) {
        auto n=static_cast<uint64_t>(s); std::ostringstream o;
        o<<n/3600<<":"<<std::setw(2)<<std::setfill('0')<<(n/60)%60<<":"<<std::setw(2)<<n%60; return o.str();
    }
    void clear() {if(shown_) {std::cerr<<'\r'<<std::string(width_,' ')<<'\r'<<std::flush; shown_=false;}}
public:
    Progress(ProgressOptions opt,std::string op,std::string input,std::string output,uint64_t total,unsigned rate=0,unsigned channels=0,uint64_t input_samples=0,unsigned delay=0)
      :opt_(opt),operation_(std::move(op)),input_(std::move(input)),output_(std::move(output)),total_(total),input_samples_(input_samples),delay_(delay),rate_(rate),channels_(channels) {
        DWORD mode; terminal_=GetConsoleMode(GetStdHandle(STD_ERROR_HANDLE),&mode)!=0;
        if(terminal_ && !opt_.disabled && !opt_.json) {
            std::cerr<<operation_<<": "<<input_<<" -> "<<output_;
            if(rate_) std::cerr<<"  "<<rate_<<" Hz  "<<channels_<<" channels";
            std::cerr<<"\n";
        }
    }
    ~Progress(){clear();}
    void update(uint64_t current,uint64_t frames,uint64_t bytes,uint64_t samples,bool final=false) {
        current_=current; frames_=frames; bytes_=bytes; samples_=samples;
        if(!final && (opt_.disabled || (!terminal_ && !opt_.json))) return;
        auto now=Clock::now(); if(!final && now-last_<std::chrono::milliseconds(opt_.interval)) return;
        last_=now; double sec=elapsed(),fraction=total_?std::min(1.0,double(current)/total_):0;
        double speed=sec>0?(operation_=="encode" && rate_ ? double(std::min(samples,input_samples_))/rate_/sec : double(current)/1048576/sec):0;
        double eta=current && total_ && current<total_?sec*(total_-current)/current:0;
        if(opt_.json && !opt_.disabled) {
            std::cerr<<"{\"operation\":\""<<operation_<<"\",\"progress\":";
            if(total_) std::cerr<<fraction; else std::cerr<<"null";
            std::cerr<<",\"processed\":"<<current<<",\"total\":";
            if(total_) std::cerr<<total_; else std::cerr<<"null";
            std::cerr<<",\"elapsed_seconds\":"<<sec<<",\"throughput\":"<<speed<<",\"frames\":"<<frames<<",\"output_bytes\":"<<bytes<<",\"eta_seconds\":";
            if(current && total_) std::cerr<<eta; else std::cerr<<"null";
            std::cerr<<",\"final\":"<<(final?"true":"false")<<"}\n";
        } else if(terminal_ && !opt_.disabled && !final) {
            CONSOLE_SCREEN_BUFFER_INFO info{}; unsigned cols=80;
            if(GetConsoleScreenBufferInfo(GetStdHandle(STD_ERROR_HANDLE),&info)) cols=std::max(1,int(info.srWindow.Right-info.srWindow.Left+1));
            unsigned bar=cols>90?20:cols>50?10:0;
            std::ostringstream s; s<<std::fixed<<std::setprecision(1)<<fraction*100<<"% ";
            if(bar) {unsigned filled=unsigned(bar*fraction); s<<'['<<std::string(filled,'#')<<std::string(bar-filled,'-')<<"] ";}
            if(operation_=="encode" && rate_) s<<duration(double(std::min(samples,input_samples_))/rate_)<<'/'<<duration(double(input_samples_)/rate_)<<' ';
            else s<<current<<'/'<<total_<<" bytes ";
            s<<frames<<" frames "<<bytes<<" B "<<duration(sec)<<" ETA "<<duration(eta)<<' '<<std::setprecision(2)<<speed<<(operation_=="encode"?"x":" MiB/s");
            auto line=s.str(); if(line.size()>=cols) line.resize(cols-1);
            clear(); std::cerr<<'\r'<<line<<std::flush; width_=line.size(); shown_=true;
        }
        if(final) clear();
    }
    void finish() {
        update(current_,frames_,bytes_,samples_,true);
        if(opt_.stats || (terminal_ && !opt_.disabled)) {
            double sec=elapsed(),out_duration=rate_?double(samples_)/rate_:0;
            std::cout<<"Output: "<<output_<<" (published); frames: "<<frames_<<"; bytes: "<<bytes_
                <<"; elapsed: "<<duration(sec)<<"; average speed: "<<(sec>0?(operation_=="encode" && rate_?double(input_samples_)/rate_/sec:double(current_)/1048576/sec):0)
                <<(operation_=="encode"?"x":" MiB/s");
            if(rate_) { if(operation_=="encode") std::cout<<"; input duration: "<<double(input_samples_)/rate_<<" s";
                std::cout<<"; output duration: "<<out_duration<<" s; actual bitrate: "<<(out_duration?bytes_*8/out_duration:0)<<" bit/s"; }
            if(operation_=="encode" && input_!="silence" && input_samples_) std::cout<<"; delay: "<<delay_<<" samples; trailing padding: "<<(samples_-input_samples_-delay_)<<" samples";
            std::cout<<'\n';
        }
    }
    void set_audio(unsigned rate,unsigned channels,uint64_t samples) {rate_=rate; channels_=channels; input_samples_=samples;}
};
}
