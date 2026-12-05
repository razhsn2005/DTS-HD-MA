#include "dtshd/encoder.hpp"
#include "dtshd/core.hpp"
#include "dtshd/matroska.hpp"
#include "dtshd/progress.hpp"
#include "dtshd/extract.hpp"
#include <charconv>
#include <deque>
#include <filesystem>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>

namespace fs = std::filesystem;
namespace {
std::string utf8(const fs::path& p) { auto s=p.u8string(); return {s.begin(),s.end()}; }
uint64_t number(const std::string& s, uint64_t maximum, const std::string& option) {
    uint64_t n=0;
    auto [end,ec]=std::from_chars(s.data(),s.data()+s.size(),n);
    if (ec!=std::errc{} || end!=s.data()+s.size() || !n || n>maximum)
        throw std::runtime_error("Invalid value for "+option);
    return n;
}
void help() {
    std::cout << R"(dtshdmaenc 0.5.0 - native DTS-HD MA + DTS Core encoder
Usage: dtshdmaenc -i input.wav -o output.dtshd [options]
       dtshdmaenc --extract-core -i input.dtshd -o core.dts
       dtshdmaenc --silence-frames COUNT -o output.dtshd [--mode MODE]
  --mode MODE      ma (default): Core + lossless XLL; core: DTS Core only;
                   xll: lossless-only, including broader rates/layouts below
  --bitrate half|full  Core bitrate; -hb / -fb aliases (MA/Core only)
                   Default: half for mono/stereo, full for multichannel
  --layout NAME    mono, stereo, 2.1, 3.0, quad, 4.0, 5.0(side), 5.1(side),
                   5.0, 5.1, 6.1, 7.1 (WAVE speaker order)
  --sample-rate N  Assert input rate; never resamples
  --predictor P    auto (default), 0, 1, 2, 3 (XLL fixed prediction)
  --entropy MODE   auto (default), linear, rice (XLL coding)
  --gapless        Native Matroska (.mka), CodecDelay/DiscardPadding; MA/XLL WAV
                   Exact duration with a decoder that honors this metadata
  --pad            Compatibility option; XLL tail zero-padding is automatic
  --no-progress    Disable progress display
  --stats          Print elapsed time, bitrate, speed and timing summary
  --progress-format text|json    Progress on stderr (default text, TTY only)
  --progress-interval MS         Update interval (default 250)
  --help / --version
MA/Core: all named layouts through 7.1, 32000/44100/48000 Hz.
6.1/7.1 use a deterministic 5.1(side) Core downmix; XLL retains all channels.
Core surround pairs render as side surrounds; XLL retains exact input speakers.
Raw MA/Core WAV encoding adds 480 leading samples of delay and flushes 1024
samples rounded to whole frames. MA preserves original PCM between the
reported delay and trailing zeros. Raw output has no automatic trimming metadata.
--gapless aligns MA delay to one complete frame and writes standard Matroska
trim metadata. Use normal FFmpeg decoding to recover exactly the source length.
XLL-only: listed layouts at 8000 12000 16000 22050 24000 32000 44100
48000 64000 88200 96000 Hz; no leading delay; final partial frames are zero-padded and reported.
PCM16/24: exact in MA/XLL. PCM32: exact subset with low 8 bits zero.
Float32: finite [-1,1], round to PCM24, ties away; +1 saturates. Not float-exact.
Core-only is lossy. Silence mode uses stereo PCM16/48000 Hz, exact frame count.
Default output is raw elementary DTS (use ffmpeg -f dts); --gapless writes MKA.
No DTSHDHDR wrapping. Raw extraction accepts elementary streams only.
Existing outputs are refused. RIFF and simple RF64 input are supported.
)";
}
}
int run_main(int argc, char** argv) {
    try {
        fs::path input,output;
        std::string layout,mode="ma";
        dtshd::EncodeOptions options;
        dtshd::ProgressOptions progress_options;
        bool gapless=false,pad=false,extract=false,coding_option=false,mode_option=false;
        uint64_t silence_frames=0;
        unsigned expected_rate=0;
        dtshd::CoreBitrate bitrate=dtshd::CoreBitrate::Default;
        auto select_bitrate=[&](const std::string& value) {
            if (value!="half" && value!="full") throw std::runtime_error("Bitrate must be half or full");
            auto selected=value=="half"?dtshd::CoreBitrate::Half:dtshd::CoreBitrate::Full;
            if (bitrate!=dtshd::CoreBitrate::Default && bitrate!=selected) throw std::runtime_error("Conflicting Core bitrate options");
            bitrate=selected;
        };
        for (int i=1; i<argc; ++i) {
            std::string a=argv[i];
            if (a=="--help" || a=="-h") { help(); return 0; }
            if (a=="--version") { std::cout << "dtshdmaenc 0.5.0\n"; return 0; }
            if (a=="-hb" || a=="-fb") { select_bitrate(a=="-hb"?"half":"full"); continue; }
            if (a=="--gapless") { gapless=true; continue; }
            if (a=="--pad") { pad=true; continue; }
            if (a=="--extract-core") { extract=true; continue; }
            if (a=="--no-progress") { progress_options.disabled=true; continue; }
            if (a=="--stats") { progress_options.stats=true; continue; }
            if (i+1==argc) throw std::runtime_error("Missing value for " + a);
            std::string value=argv[++i];
            if (a=="-i") input=fs::path(std::u8string(value.begin(),value.end()));
            else if (a=="-o") output=fs::path(std::u8string(value.begin(),value.end()));
            else if (a=="--bitrate") select_bitrate(value);
            else if (a=="--layout") layout=value;
            else if (a=="--mode") {
                if (value!="ma" && value!="core" && value!="xll") throw std::runtime_error("Mode must be ma, core or xll");
                mode=value; mode_option=true;
            } else if (a=="--entropy") {
                if (value!="auto" && value!="linear" && value!="rice") throw std::runtime_error("Invalid entropy mode");
                options.entropy=value; coding_option=true;
            } else if (a=="--predictor") {
                if (value=="auto") options.predictor=-1;
                else if (value.size()==1 && value[0]>='0' && value[0]<='3') options.predictor=value[0]-'0';
                else throw std::runtime_error("Invalid predictor order");
                coding_option=true;
            } else if (a=="--sample-rate") expected_rate=static_cast<unsigned>(number(value,384000,a));
            else if (a=="--silence-frames") silence_frames=number(value,UINT64_MAX/1024,a);
            else if (a=="--progress-interval") progress_options.interval=static_cast<unsigned>(number(value,UINT_MAX,a));
            else if (a=="--progress-format") {
                if (value!="text" && value!="json") throw std::runtime_error("Progress format must be text or json");
                progress_options.json=value=="json";
            } else throw std::runtime_error("Unknown option: " + a);
        }
        if (output.empty() || (input.empty() && !silence_frames)) { help(); return 2; }
        if (silence_frames && !input.empty()) throw std::runtime_error("Choose WAV input or --silence-frames");
        if (extract) {
            if (gapless || bitrate!=dtshd::CoreBitrate::Default || silence_frames || mode_option || coding_option || pad || !layout.empty() || expected_rate)
                throw std::runtime_error("Extraction accepts only input/output and progress options");
            SetConsoleCtrlHandler(dtshd::interrupt_handler,TRUE);
            dtshd::extract_core(input,output,progress_options);
            return 0;
        }
        if (mode=="xll" && bitrate!=dtshd::CoreBitrate::Default) throw std::runtime_error("Core bitrate does not apply to XLL-only output");
        if (mode=="core" && coding_option) throw std::runtime_error("XLL prediction/entropy options do not apply to Core-only output");
        if (gapless && (mode=="core" || silence_frames || output.extension()!=L".mka"))
            throw std::runtime_error("--gapless requires MA/XLL WAV encoding to an .mka file");
        SetConsoleCtrlHandler(dtshd::interrupt_handler,TRUE);
        std::unique_ptr<dtshd::WaveReader> wav;
        dtshd::AudioFormat audio;
        if (silence_frames) {
            audio.rate=48000; audio.wave_mask=3; audio.channels=2;
            audio.input_bits=audio.valid_bits=audio.encoded_bits=16;
            audio.samples=silence_frames*512;
        } else { wav=std::make_unique<dtshd::WaveReader>(input); audio=wav->format(); }
        auto cfg=dtshd::configure(audio,layout);
        if (expected_rate && expected_rate!=audio.rate) throw std::runtime_error("Input rate differs from --sample-rate");
        std::unique_ptr<dtshd::CoreEncoder> core;
        if (mode!="xll") {
            dtshd::configure_core(cfg);
            core=std::make_unique<dtshd::CoreEncoder>(cfg.audio,bitrate);
        }
        const unsigned pipeline_delay=core && wav?dtshd::CoreEncoder::delay:0;
        const unsigned prefix=gapless && core?cfg.frame_samples-pipeline_delay:0;
        const unsigned delay=pipeline_delay+prefix;
        unsigned prefix_remaining=prefix;
        const uint64_t flush=core && wav?dtshd::CoreEncoder::flush:0;
        const uint64_t frames=(audio.samples+prefix+flush+cfg.frame_samples-1)/cfg.frame_samples;
        const uint64_t padding=frames*cfg.frame_samples-audio.samples-delay;
        dtshd::Output output_file(output);
        auto& out=output_file.stream();
        dtshd::Progress progress(progress_options,"encode",wav?utf8(input):"silence",utf8(output),audio.samples,audio.rate,audio.channels,audio.samples,delay);
        std::unique_ptr<dtshd::MatroskaWriter> mux;
        if (gapless) mux=std::make_unique<dtshd::MatroskaWriter>(out,cfg,audio.samples,delay,frames);
        dtshd::EncodeStats stats;
        uint64_t bytes=0,core_bytes=0;
        std::deque<int32_t> delayed(size_t(pipeline_delay)*audio.channels,0);
        for (uint64_t frame=0; frame<frames; ++frame) {
            if (dtshd::cancelled.load()) throw std::runtime_error("Cancelled");
            const unsigned lead=std::min(prefix_remaining,cfg.frame_samples);
            auto samples=wav?wav->read(cfg.frame_samples-lead):std::vector<int32_t>{};
            if (lead) samples.insert(samples.begin(),size_t(lead)*audio.channels,0);
            prefix_remaining-=lead;
            samples.resize(size_t(cfg.frame_samples)*audio.channels,0);
            dtshd::Bytes encoded;
            if (core) { encoded=core->encode(samples); core_bytes+=encoded.size(); }
            if (mode!="core") {
                if (pipeline_delay) {
                    delayed.insert(delayed.end(),samples.begin(),samples.end());
                    for (auto& value:samples) { value=delayed.front(); delayed.pop_front(); }
                }
                auto extension=dtshd::encode_frame(cfg,samples,options,stats);
                // TS 102 114, Figure 7-5: DWORD alignment padding lies OUTSIDE Core FSIZE.
                while (encoded.size()%4) encoded.push_back(0);
                encoded.insert(encoded.end(),extension.begin(),extension.end());
            }
            if (mux) mux->frame(frame,encoded);
            else out.write(reinterpret_cast<const char*>(encoded.data()),static_cast<std::streamsize>(encoded.size()));
            if (!out) throw std::runtime_error("Output write failed");
            bytes=mux?static_cast<uint64_t>(out.tellp()):bytes+encoded.size();
            progress.update(std::min((frame+1)*cfg.frame_samples-prefix,audio.samples),frame+1,bytes,(frame+1)*cfg.frame_samples);
        }
        if (mux) mux->finish();
        output_file.finish();
        progress.finish();
        std::cout << "Encoded " << (mode=="ma"?"DTS-HD MA + DTS Core":mode=="core"?"DTS Core (lossy)":"XLL-only lossless")
                  << ": " << (mode=="core" && audio.channels>6?6:audio.channels) << " channels, " << audio.rate << " Hz, " << audio.encoded_bits << " bits\n"
                  << "input_samples=" << audio.samples << " delay_samples=" << delay << " padding_samples=" << padding
                  << " frames=" << frames << " bytes=" << bytes << " core_bytes=" << core_bytes << "\n";
        if (gapless) std::cout << "playback=metadata-trimmed samples=" << audio.samples << " alignment_prefix=" << prefix
            << "; sample-exact with validated FFmpeg decoding; players ignoring trim metadata play padding.\n";
        if (!gapless && mode=="xll" && padding) std::cout << "Appended " << padding << " zero samples/channel; raw output has no automatic original-length trimming metadata.\n";
        if (core && cfg.audio.channels<=6 && (cfg.audio.wave_mask & 48)) std::cout << "Core fallback renders the input back-surround pair as side surrounds; MA/XLL preserves the original speaker mask.\n";
        if (core && cfg.audio.channels>6) std::cout << "Core presentation: 5.1(side) from " << audio.channels
            << " input channels, back contributions at Q15 23170, global half-gain."
            << (mode=="ma"?" Original XLL unchanged.\n":"\n");
        if (core) std::cout << "core_bitrate=" << (core->full_rate()?"full":"half") << " core_frame_bytes=" << core->frame_bytes()
            << " core_actual_bps=" << std::fixed << (double(core->frame_bytes())*8*audio.rate/core->frame_samples()) << "\n";
        if (mode!="core") std::cout << "fixed_orders=" << stats.orders[0] << ',' << stats.orders[1] << ',' << stats.orders[2] << ',' << stats.orders[3]
                  << " linear_channel_segments=" << stats.linear_segments << " rice_channel_segments=" << stats.rice_segments << "\n";
        if (audio.floating) std::cout << "Float32 converted deterministically to PCM24; not float-bit-exact.\n";
        if (!audio.floating && audio.input_bits==32) std::cout << "PCM32 exact subset: low 8 bits verified zero; decode MA/XLL as PCM32 to restore left alignment.\n";
        return 0;
    } catch (const std::exception& e) { std::cerr << "dtshdmaenc: " << e.what() << '\n'; return 1; }
}
#ifdef _WIN32
int wmain(int argc, wchar_t** argv) {
    std::vector<std::string> strings;
    for (int i=0; i<argc; ++i) strings.push_back(utf8(fs::path(argv[i])));
    std::vector<char*> pointers;
    for (auto& s : strings) pointers.push_back(s.data());
    return run_main(argc,pointers.data());
}
#else
int main(int argc, char** argv) { return run_main(argc,argv); }
#endif
