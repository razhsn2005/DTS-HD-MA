# dtshdmaenc — Encoder Specification Sheet

**Product version:** 0.5.0
**Document date:** 2026-11-16
**Target:** native Windows x64 command-line application
**Executable:** `dtshdmaenc.exe`

This sheet describes the implemented and tested release. It distinguishes supported encoding profiles from capabilities of the wider DTS format. Technical authority is the supplied `DTS_HD_MA.pdf`, ETSI TS 102 114 V1.3.1 (2011-08). Independent decoding establishes interoperability for the tested subset; it is not DTS certification.

## 1. Product overview

The encoder accepts uncompressed WAV audio and produces DTS-HD Master Audio using the DTS Lossless Extension (XLL), optionally accompanied by a standard DTS Coherent Acoustics Core. The supplied DTSENC coding source is compiled into the application. No external encoder or decoder is required at runtime.

| Property | Specification |
|---|---|
| Implementation | Modern C++20, CMake build |
| Platform | Windows x64; PE x86-64 executable |
| Delivered toolchain | MinGW-w64 GCC 16.2.0, Release build |
| Runtime dependencies | Windows system DLLs, including Universal CRT; static C++ runtime |
| Processing | Streaming, bounded frame buffers; integer XLL pipeline |
| Default operation | Combined DTS-HD MA + DTS Core |
| Output packaging | Raw elementary DTS, or native Matroska with `--gapless` |
| Optimization status | Integration correctness prioritized; no new optimization work in 0.5.0 |

## 2. Encoding modes and native profiles

| Mode | Audio configuration | Rates | Output |
|---|---|---|---|
| `ma` (default) | Twelve listed mono-through-7.1 layouts | 32,000 / 44,100 / 48,000 Hz | Core + EXSS/XLL; lossless MA and lossy Core fallback |
| `core` | Same configurations as `ma` | Same rates | Standalone lossy DTS Core |
| `xll` | All layouts listed below | All XLL rates below | Lossless-only EXSS/XLL; no Core fallback |

**XLL rates:** 8,000; 12,000; 16,000; 22,050; 24,000; 32,000; 44,100; 48,000; 64,000; 88,200; 96,000 Hz.

Unsupported mode/rate/layout combinations are rejected. There is no automatic resampling or creation of additional Core channel extensions. 6.1/7.1 inputs receive the explicit Core-only downmix below; their lossless presentation is unchanged.

## 3. Input formats and sample preservation

| Input | Supported behavior |
|---|---|
| Signed PCM16 | Full integer range preserved exactly in MA/XLL |
| Signed PCM24 | Full integer range preserved exactly in MA/XLL |
| Signed PCM32 | Exact subset only: every sample must have its low eight bits zero; includes supported left-aligned 24-valid-bit storage |
| IEEE float32 | Deterministic conversion to PCM24; arbitrary floating-point bits are not preserved |

PCM32 samples with nonzero low eight bits are rejected, including samples encountered late in an input. Accepted PCM32 is divided exactly by 256 for coding; decode into a signed PCM32 container to recover the original left alignment.

Float conversion accepts only finite values in `[-1, 1]`: multiply by 8,388,608, round halfway away from zero, and clamp positive full scale to 8,388,607. NaN, infinity and out-of-range values are rejected. No dither is applied. Integer XLL samples never pass through floating-point arithmetic. The inherited lossy Core analysis retains its floating-point filters.

Supported containers are little-endian RIFF/WAVE and simple RF64, with PCM or WAVEFORMATEXTENSIBLE signaling. RF64 requires a leading 28-byte `ds64` payload with no extra size-table entries. Parsing checks chunk bounds, alignment, supported GUIDs and relevant size/sample-count consistency. RIFX, BW64/Wave64, multiple data chunks and additional RF64 size tables are unsupported. Unicode file paths are supported.

## 4. Channel layouts

Since 0.2.1, the CLI uses explicit `(side)` names for side surrounds. Plain `5.0` and `5.1` now select back surrounds; the old `-back` aliases are rejected. Quote side-layout arguments in PowerShell. Historical release artifacts and the supplied Core reference retain their original names.

Samples are interleaved in ascending WAVE speaker-bit order. Masks below are WAVE input masks, not DTS bitstream speaker masks.

| CLI layout | Channels | Speakers in input order | WAVE mask | Combined/Core support |
|---|---:|---|---|---|
| `mono` | 1 | FC | `0x004` | 32/44.1/48 kHz |
| `stereo` | 2 | FL, FR | `0x003` | 32/44.1/48 kHz |
| `2.1` | 3 | FL, FR, LFE | `0x00B` | 32/44.1/48 kHz |
| `3.0` | 3 | FL, FR, FC | `0x007` | 32/44.1/48 kHz |
| `quad` | 4 | FL, FR, BL, BR | `0x033` | 32/44.1/48 kHz |
| `4.0` | 4 | FL, FR, FC, BC | `0x107` | 32/44.1/48 kHz |
| `5.0(side)` | 5 | FL, FR, FC, SL, SR | `0x607` | 32/44.1/48 kHz |
| `5.1(side)` | 6 | FL, FR, FC, LFE, SL, SR | `0x60F` | 32/44.1/48 kHz |
| `5.0` | 5 | FL, FR, FC, BL, BR | `0x037` | 32/44.1/48 kHz |
| `5.1` | 6 | FL, FR, FC, LFE, BL, BR | `0x03F` | 32/44.1/48 kHz |
| `6.1` | 7 | FL, FR, FC, LFE, BC, SL, SR | `0x70F` | 32/44.1/48 kHz; 5.1 Core |
| `7.1` | 8 | FL, FR, FC, LFE, BL, BR, SL, SR | `0x63F` | 32/44.1/48 kHz; 5.1 Core |

FL/FR: front left/right; FC: front center; LFE: low-frequency effects; BL/BR: back left/right; BC: back center; SL/SR: side left/right.

Mono and stereo have default masks. Other inputs lacking a mask require an explicit `--layout`. A layout conflicting with an existing input mask is rejected. The encoder maps WAVE ordering to the required DTS ordering internally.

For back-surround inputs (`quad`, `5.0`, `5.1`), the Core AMODE surround pair renders as side surrounds. XLL preserves the exact input speaker locations.

For 6.1/7.1, Core FL/FR/FC/LFE each receive half the corresponding source. Core SL/SR receive half of the sum of source SL/SR and the corresponding back contribution at Q15 `23170/32768`; BC contributes to both in 6.1, BL/BR to left/right in 7.1. Results round halfway away from zero at source integer precision. Global half gain prevents overload in this matrix; no channel is dropped. This is a documented authoring policy using specification routing/coefficient tables, not a mandatory universal DTS matrix. See [exact formulas](docs/v0.5-design.md).

## 5. Lossless coding and stream structure

| Mechanism | Implemented profile |
|---|---|
| Extension substream | One EXSS, index 0; one asset and presentation |
| Metadata | Static metadata each frame; explicit sample rate, resolution, speakers and duration |
| XLL | Version 1; one frequency band and one channel set |
| Prediction | Fixed orders 0–3, automatic or forced; frame-local histories |
| Residual coding | Linear binary or Rice; automatic or forced |
| Integer integrity | Wider prediction intermediates and explicit representability/overflow checks |
| Navigation | Explicit segment sizes and NAVI entries; zero alignment padding |
| MA asset mode | Coding mode 0; component mask `0x201` for external Core plus XLL |
| Core association | Backward-compatible Core present; index 0/0 |
| Lossless-only asset mode | Coding mode 1; no Core |
| XLL audio representation | Complete original-audio residuals, rather than correction against decoded Core |
| Alignment | Core followed by optional zero DWORD padding and EXSS/XLL |
| CRC | Polynomial `0x1021`, initial `0xFFFF`, non-reflected, no final XOR |
| Protected structures | EXSS, XLL common/channel headers, NAVI and emitted MSB0 segments |

Random input may expand: lossless does not guarantee compression. Forced predictor/entropy settings that exceed a representable allocation fail clearly. Adaptive LPC, hybrid Rice, pairwise decorrelation, MSB/LSB splitting and multiband synthesis are not emitted.

The specification discrepancy register, including NAVI pseudocode interpretation, is retained in [architecture and feasibility](docs/architecture-and-feasibility.md). Detailed emitted-field authority is in [Core integration](docs/core-integration.md).

## 6. Core compatibility and bitrate

The existing Core coding source and original `dtsenc.exe` remain unchanged. Default settings preserve established frame bytes; selectable bitrate changes the allocation budget. Filter behavior and the previously documented LFE response are preserved. Core CRC remains disabled (`CPF=0`).

Default rates (explicit selections are listed in [the bitrate table](docs/core-bitrates.md)):

| Core profile | Samples/channel/frame | Core bytes/frame | Core bitrate |
|---|---:|---:|---:|
| Stereo 44.1 kHz | 512 | 1,114 | 767,615.625 bit/s |
| Stereo 48 kHz | 512 | 1,024 | 768,000 bit/s |
| 5.1(side) 48 kHz | 1,024 | 4,026 | 1,509,750 bit/s |

Combined streams add alignment, EXSS headers and variable-rate XLL payload. Alignment is outside the Core frame size. There is no fixed overall MA bitrate, PBR smoothing or guaranteed transport bitrate ceiling. See [inherited compatibility notes](DTSENC/COMPATIBILITY.md).

## 7. Timing, padding and exact reconstruction

For raw WAV encoding in `ma`/`core`, let `N` be source samples per channel and `F` be 512 for mono/stereo or 1,024 for multichannel. The inherited Core flush is 1,024 input samples:

```text
T = ceil((N + 1024) / F) * F
MA decoded timeline = 480 zeros | N original samples | T - N - 480 zeros
```

All quantities are per channel. The Core and XLL paths have matching frame counts and presentation durations. The CLI reports input, leading-delay and trailing-padding counts. Recover the exact source sequence by retaining decoded MA sample indices `[480, 480 + N)`. Raw output carries no implemented automatic original-length trimming metadata. Core reconstruction remains lossy.

XLL-only has no leading delay:

| XLL sample rates | Samples/channel/frame |
|---|---:|
| 8 / 12 kHz | 128 |
| 16 / 22.05 / 24 kHz | 256 |
| 32 / 44.1 / 48 kHz | 512 |
| 64 / 88.2 / 96 kHz | 1,024 |

A partial XLL-only tail is automatically completed with reported trailing zeros; `--pad` is an accepted compatibility no-op. Synthetic silence uses stereo PCM16 at 48 kHz and emits exactly the requested frame count, without extra flush frames.

With `--gapless`, MA/XLL WAV encoding writes `.mka`. For MA, `P=F-480` zeros are prepended to the Core input, `D=F`, and `T=ceil((N+P+1024)/F)*F`. XLL-only has `D=0`, `T=ceil(N/F)*F`. The container signals `CodecDelay=D` and per-block end `DiscardPadding`; nanoseconds are rounded from exact integer counts. The source sequence is unchanged. A supported metadata-honoring workflow returns exactly N samples, with no user trimming. Raw output remains padded.

```powershell
.\dtshdmaenc.exe --gapless -i input.wav -o output.mka
ffmpeg -v error -xerror -i output.mka -c:a pcm_s24le restored.wav
```

Use PCM16 or PCM32 output for those source storage types. FFmpeg validation establishes this workflow; other players, hardware passthrough, seeking, and arbitrary remux/concatenation are not guaranteed. The writer emits one audio track, no lacing or Cues, and no private trim tags. `--gapless` rejects Core-only, extraction and synthetic silence mode, and requires `.mka`. The reported playback status is `metadata-trimmed`.

## 8. Command-line reference

```text
dtshdmaenc -i input.wav -o output.dtshd [options]
dtshdmaenc --extract-core -i input.dtshd -o core.dts
dtshdmaenc --silence-frames COUNT -o output.dtshd [--mode MODE]
```

| Option | Values / behavior |
|---|---|
| `-i PATH` | WAV input, or raw DTS input for extraction |
| `-o PATH` | Required destination; existing paths refused |
| `--mode MODE` | `ma` (default), `core`, `xll` |
| `--bitrate half\|full` | Select Core budget; aliases `-hb` / `-fb`; default half mono/stereo, full multichannel |
| `--layout NAME` | One of the twelve layouts above |
| `--sample-rate N` | Assert input rate; does not resample |
| `--predictor P` | `auto` (default), `0`, `1`, `2`, `3`; MA/XLL only |
| `--entropy MODE` | `auto` (default), `linear`, `rice`; MA/XLL only |
| `--gapless` | Native `.mka` with automatic delay/tail metadata; MA/XLL WAV only |
| `--pad` | Compatibility no-op; XLL final-frame padding is automatic |
| `--extract-core` | Copy supported embedded/raw Core bytes without decoding/re-encoding |
| `--silence-frames COUNT` | Generate a positive number of stereo/48 kHz silent frames; replaces WAV input |
| `--no-progress` | Disable progress display |
| `--stats` | Print elapsed time, bitrate, speed and timing summary |
| `--progress-format FORMAT` | `text` (default, terminal only) or `json`; progress goes to stderr |
| `--progress-interval MS` | Update interval; default 250 ms |
| `--help` | Show usage |
| `--version` | Show executable version |

Extraction accepts input/output and progress options only. Core-only mode rejects XLL prediction/entropy options. Final summaries go to stdout. Ctrl+C/Ctrl+Break cancellation is checked between frames.

Examples:

```powershell
.\dtshdmaenc.exe -i stereo.wav -o stereo.dtshd
.\dtshdmaenc.exe -i surround.wav -o surround.dtshd --layout "5.1(side)" --stats
.\dtshdmaenc.exe --mode core -i stereo.wav -o stereo.dts
.\dtshdmaenc.exe --mode xll -i surround71.wav -o surround71.dtshd --layout 7.1 --pad
.\dtshdmaenc.exe --extract-core -i stereo.dtshd -o fallback.dts
.\dtshdmaenc.exe --silence-frames 100 -o silence.dtshd
```

## 9. Files, extraction and failure handling

Default output is raw elementary DTS; `.dtshd` is a filename convention, not a `DTSHDHDR` wrapper. The extractor supports 16-bit big/little-endian raw Core packing, skips supported EXSS with header CRC checking, and checks alignment. It does not support 14-bit packing, asset-internal nested Core or arbitrary media containers.

Encoding and extraction stage output at `<output>.dtsenc-work/stream`. Publication uses a same-volume Windows rename without replacement. Existing final files or staging directories are refused. Handled encoding failures remove partial staging data with bounded cleanup retries. Persistent external locks can prevent cleanup; retained paths are diagnosed. If final publication fails after completion, the complete staging file is preserved and its recovery path reported.

## 10. Decoder use and verification

Force the DTS demuxer for raw output:

```powershell
ffmpeg -v error -xerror -err_detect crccheck+explode -f dts -i output.dtshd -c:a pcm_s24le restored.wav
ffmpeg -v error -core_only 1 -f dts -i output.dtshd -c:a pcm_s24le fallback.wav
```

Use `pcm_s16le` for original PCM16, and `pcm_s32le` for the exact PCM32 subset. MA output retains the delay/padding described above. The Core-only command decodes the lossy fallback.

Release 0.5.0 passed **2,053 primary fixture cases** and **294,577,196 compared PCM values**, including **988 automatic gapless cases**. All **nine CTest suites** pass and **719 v0.4 raw fixture streams** remain byte-identical (including the required 384 historical fixtures). Detailed corpus counts, PCM SHA-256 matches, boundary tests, Core downmix/extraction checks, endurance measurements and historical byte-preservation evidence are recorded in [the validation report](docs/validation.md). Gapless acceptance uses ordinary FFmpeg decoding of native Matroska with no trimming filter or PCM slicing. Raw-stream validation separately checks the complete padded timeline.

FFmpeg and libdcadec are external binaries with shared decoder ancestry, not independent decoder lineages. No licensed reference-decoder or hardware certification was performed. The user's separately reported 165-test suite was not available; these results describe the actual repository suites. See [validation](docs/validation.md) for counts, hashes, reproduction and limitations.

## 11. Build, source and tests

Requires Windows x64, CMake 3.24+ and a C++20 compiler. The delivered build uses MinGW-w64; other toolchains require their own validation. Both `include/` and supplied `DTSENC/src/` are required.

```powershell
cmake -S . -B build/release -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cmake --build build/release
```

Automated tests additionally require Python 3.12+ and FFmpeg/ffprobe; Python uses only the standard library. Enable `BUILD_TESTING`, build and run CTest. The unchanged Core source is built as a reference oracle; an original Core executable is optionally tested when available.

```powershell
cmake -S . -B build/release -DBUILD_TESTING=ON
cmake --build build/release
ctest --test-dir build/release --output-on-failure
python tests/secondary_decoder.py --dcadec path/to/dcadec.exe --work build/release/combined-validation
python tests/secondary_decoder.py --dcadec path/to/dcadec.exe --work build/release/validation
```

Core modules: WAV reader (`src/wav.cpp`), integer XLL/EXSS encoder (`src/encoder.cpp`), bit writer/CRC (`src/bitstream.cpp`), Core adapter (`src/core.cpp`), native Matroska writer (`src/matroska.cpp`), CLI/scheduling/access-unit assembly (`src/main.cpp`), and file/progress/extraction helpers (`include/dtshd/`).

## 12. Explicit limitations and rights

- No arbitrary full-range PCM32, packed 20-bit input or rates above 96 kHz. High-rate multiband synthesis and full32 interoperability remain unresolved as documented in the conformance report.
- Combined/Core supports all twelve named layouts at 32/44.1/48 kHz; 6.1/7.1 Core fallback is 5.1(side). Other supported rates require XLL-only mode.
- No automatic raw-stream original-duration trimming, resampling, arbitrary custom downmix matrices, adaptive LPC, channel decorrelation, multiband XLL, multiple assets/channel sets, embedded downmixes or DTS:X objects.
- No proprietary DTSHDHDR wrapper, Blu-ray/DVD authoring, HDMI transport validation, PBR guarantee or DTS hardware certification.
- No guaranteed compression ratio or performance target; current measured encode/decode times are in the validation report.
- Patent licenses, source distribution rights, trademarks and certification are separate from codec implementation. No freedom-to-operate or patent-expiration claim is made. No project-wide license has been assigned; the supplied Core source's distribution license has not been independently established.

See [conformance and unresolved requirements](docs/conformance.md), [integration architecture](docs/core-integration.md), [validation](docs/validation.md), and [CLI overview](README.md) for supporting evidence.

See [selectable Core bitrate](docs/core-bitrates.md) for half/full controls, achieved rates, allocation behavior and validation.

## 13. Container interoperability

`--gapless` uses the native writer to preserve the original source count and signal standard playback trimming, validated by FFmpeg. `tools/mux_matroska.py` remains a plain external FFmpeg stream-copy helper for existing raw files; it cannot infer original counts and retains padding. See [workflow and trimming limits](docs/container-interoperability.md).

## v0.6 investigation status

The requested PCM32 and 176.4/192 kHz expansion remains blocked, not released. Current capabilities above still describe v0.5.0. Executed decoder probes and the precise specification/interoperability constraints are recorded in [v0.6 findings](docs/v0.6-design.md). No new precision/rate profile or certification is claimed.
