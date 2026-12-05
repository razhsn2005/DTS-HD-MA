# dtshdmaenc 0.5.0

Native C++20 Windows x64 **DTS-HD Master Audio + DTS Core** encoder. The default produces genuine lossless XLL with a standard, independently extractable DTS Core fallback. The supplied DTSENC analysis and quantizer are reused with an adapted frame coder; no external encoder or decoder is used at runtime.

The executable is `dtshdmaenc.exe` in this directory. See [validation](docs/validation.md), [conformance](docs/conformance.md), and [integration architecture](docs/core-integration.md).

## Usage

```powershell
# Combined DTS-HD MA + standard DTS Core (default)
.\dtshdmaenc.exe -i stereo.wav -o stereo.dtshd
.\dtshdmaenc.exe -i surround.wav -o surround.dtshd --layout "5.1(side)" --stats

# Sample-exact playback with standard Matroska trimming metadata
.\dtshdmaenc.exe --gapless -i input.wav -o output.mka
ffmpeg -v error -xerror -i output.mka -c:a pcm_s24le restored.wav

# 7.1 lossless presentation with a documented 5.1(side) Core downmix
.\dtshdmaenc.exe -i surround71.wav -o surround71.dtshd --layout 7.1 -fb

# Standalone DTS Core, preserving the original encoder's frame bytes
.\dtshdmaenc.exe --mode core -i input.wav -o output.dts

# Broader lossless-only profiles from the previous release
.\dtshdmaenc.exe --mode xll -i eight-channel.wav -o eight-channel.dtshd --layout 7.1

# Copy embedded Core without decoding/re-encoding
.\dtshdmaenc.exe --extract-core -i stereo.dtshd -o fallback.dts

# Explicit number of stereo/48 kHz/PCM16 silent frames
.\dtshdmaenc.exe --silence-frames 100 -o silence.dtshd
.\dtshdmaenc.exe --mode core --silence-frames 100 -o silence.dts
.\dtshdmaenc.exe --help
```

## Core bitrate

Use `--bitrate half` (`-hb`) or `--bitrate full` (`-fb`) in MA/Core mode. Default: half for mono/stereo, full for multichannel. Selection changes the quantizer budget; MA remains lossless. At 48 kHz the Core rates are exactly 768,000 / 1,509,750 bit/s. At 44.1 kHz stereo they are 767,615.625 / 1,509,735.9375 bit/s.

## Supported profiles

| Mode | Channels/layouts | Sample rates | Behavior |
|---|---|---|---|
| `ma` (default) | Twelve named layouts from mono through 7.1 | 32, 44.1, 48 kHz | Lossless XLL plus selectable-rate Core |
| `core` | Same profiles as `ma` | Same | Lossy Core only |
| `xll` | Twelve layouts spanning mono through 7.1 | Listed rates through 96 kHz | Lossless-only; no Core fallback |

Combined support includes twelve layouts at 32/44.1/48 kHz. For 6.1/7.1, only the Core receives a deterministic 5.1(side) downmix: back channels contribute to the corresponding surrounds (BC to both), using Q15 23170 and global half gain for headroom. Front/center/LFE remain separate. XLL preserves every original channel. See [the exact matrix and authority](docs/v0.5-design.md). Core-only encoding of these inputs also produces the documented six-channel downmix. No resampling or high-rate Core adaptation is implemented.

XLL rates in Hz: **8000, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000**. Layout names: `mono`, `stereo`, `2.1`, `3.0`, `quad`, `4.0`, `5.0(side)`, `5.1(side)`, `5.0`, `5.1`, `6.1`, `7.1`. WAVE interleaving follows speaker-bit order. `5.1(side)` means FL/FR/FC/LFE/SL/SR, mask `0x60f`; `5.1` uses back surrounds. For `quad`, `5.0` and `5.1`, Core fallback renders the surround pair as side surrounds; lossless MA retains the input back positions. `quad` is FL/FR/BL/BR; `4.0` is FL/FR/FC/BC. Mono and stereo have default masks; other unmasked inputs require `--layout`. An existing conflicting mask is rejected.

| WAV samples | MA / XLL behavior |
|---|---|
| Signed PCM16 / PCM24 | Original integer values preserved exactly |
| Signed PCM32, including 24 valid bits in 32-bit extensible storage | Exact subset only: every sample must have its low eight bits zero. Decode to PCM32 to restore left alignment. Nonzero low bits are rejected, including late in the file. |
| Float32 | Finite values in `[-1,1]` converted deterministically to PCM24. Multiply by 8,388,608, round halfway away from zero, saturate +1 to 8,388,607. This does not preserve arbitrary floating-point bits. |

The same input conversion feeds the Core path, which is lossy. No floating-point arithmetic is used in the integer XLL pipeline; the inherited Core analysis uses its existing floating-point filters.

## Timing and exact comparisons

**Raw MA/Core WAV encoding preserves DTSENC's 480-sample delay and 1,024-sample input flush.** With `N` input samples/channel and frame size `F`, output has `T = ceil((N + 1024) / F) * F` samples/channel. `F` is 512 for mono/stereo and 1,024 for multichannel. The MA PCM is exactly:

```text
480 zero samples | N original input samples | T - N - 480 zero samples
```

Every channel follows this timeline. The CLI reports `input_samples`, `delay_samples` and `padding_samples`. Raw streams do not carry implemented original-length trimming metadata. To recover exactly the original sequence, retain decoded samples `[480, 480 + N)` in MA mode. Do not compare an untrimmed decoder output with the original WAV and call the differing lengths a lossless success. The automated tests verify the entire padded timeline and the exact original samples. Core and MA are aligned to the same presentation timeline.

XLL-only output has zero leading delay. Its frame size is 128 samples at 8/12 kHz, 256 at 16/22.05/24 kHz, 512 at 32/44.1/48 kHz and 1,024 at 64/88.2/96 kHz. Nonintegral tails automatically receive the minimum zeros needed to complete the fixed-duration frame; the CLI reports the appended count. `--pad` is retained as a compatibility no-op. `--silence-frames` instead emits exactly the requested number of stereo/48 kHz frames, without extra flush frames.

`--gapless` writes native Matroska for MA/XLL WAV input. Normal FFmpeg decoding returns exactly `N` original samples/channel without filters or manual trimming. MA adds 32 (mono/stereo) or 544 (multichannel) input zeros to align its total delay to one frame; standard `CodecDelay` and `DiscardPadding` remove delay/tail during playback. This changes only the explicitly selected container workflow. Metadata-ignoring players still play padding. Core fallback is lossy and automatically trimmed to the same count. See [container details and limitations](docs/container-interoperability.md).

## Coding, progress and files

`--predictor auto|0|1|2|3` and `--entropy auto|linear|rice` retain the existing XLL coding choices. Auto selects fixed prediction and binary/Rice coding with exact integer reconstruction. Forced combinations that exceed a representable allocation fail. Core-only mode rejects XLL coding options. `--sample-rate N` asserts the source rate; it never resamples.

Progress options are `--no-progress`, `--stats`, `--progress-format text|json` and `--progress-interval MS`. Text progress appears on a terminal; JSON progress is written to stderr. Final summaries go to stdout. Ctrl+C/Ctrl+Break cancellation is handled between frames.

Input is little-endian RIFF/WAVE or simple RF64 with a leading 28-byte `ds64` payload and no additional size-table entries. PCM and WAVEFORMATEXTENSIBLE are supported. RIFX, BW64/Wave64, multiple data chunks and RF64 extra size tables are rejected. Unicode input/output paths work in the new executable.

Existing outputs are never overwritten. Encoding/extraction stages data under `<output>.dtsenc-work/stream` and publishes it by a same-volume, no-replace Windows rename. Handled encoding errors remove partial output. If completed-output publication fails, the complete staging file is preserved and its path is reported for recovery. An existing staging directory is refused rather than reused.

Default output is **raw elementary DTS**; `--gapless` selects native `.mka`. Neither uses a proprietary `DTSHDHDR` chunked wrapper. Use `-f dts` explicitly with FFmpeg, especially for `.dtshd` filenames:

```powershell
ffmpeg -v error -xerror -err_detect crccheck+explode -f dts -i output.dtshd -c:a pcm_s24le restored.wav
ffmpeg -v error -core_only 1 -f dts -i output.dtshd -c:a pcm_s24le fallback.wav
```

Use `pcm_s16le` for original PCM16 and `pcm_s32le` for the exact PCM32 subset. The first command preserves MA samples and the documented delay/tail; the second intentionally decodes the lossy fallback. The inherited Core is 768,000 bit/s at 48 kHz stereo, 767,615.625 bit/s at 44.1 kHz stereo, or 1,509,750 bit/s at 48 kHz 5.1(side). MA adds variable-rate XLL. No transport bitrate ceiling or hardware certification is claimed.

## Build and test

Requires Windows x64, CMake 3.24+, C++20 and Ninja or another CMake generator. The delivered executable uses MinGW-w64 with static C++ runtime and only Windows system DLLs. Both `include/` and the supplied `DTSENC/src/` must be present.

```powershell
cmake -S . -B build/release -G Ninja -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=OFF
cmake --build build/release
```

Tests additionally require Python 3.12+ and FFmpeg/ffprobe on PATH (or corresponding CMake cache paths). No Python packages are required. `dtsenc_reference` is built directly from the unchanged supplied source for differential tests. An original `dtsenc.exe` in the source root is also tested when present; `-DLEGACY_DTSENC=path` overrides it.

```powershell
cmake -S . -B build/release -DBUILD_TESTING=ON
cmake --build build/release
ctest --test-dir build/release --output-on-failure
python tests/secondary_decoder.py --dcadec path/to/dcadec.exe --work build/release/combined-validation
python tests/secondary_decoder.py --dcadec path/to/dcadec.exe --work build/release/validation
```

The optional historical libdcadec validator is revision `b93deed1a231dd6dd7e39b9fe7d2abe05aa00158`. It shares ancestry with FFmpeg and is not counted as a separate decoder lineage. Tests record source/stream hashes, exact PCM counts, metadata, CRCs, Core byte preservation, fallback decoding and output recovery under a real Windows sharing lock.

No optimization work was added for this integration. Rates above 96 kHz, arbitrary full-resolution PCM32, universal player gapless compatibility and commercial/hardware profile certification remain outside the implemented subset. Source ownership, patent licenses, trademark use and DTS certification remain separate matters; see the conformance report.

Layout naming (since 0.2.1): `5.0(side)` / `5.1(side)` select side surrounds; `5.0` / `5.1` select back surrounds. Previous `-back` names are rejected. Quote names containing parentheses in PowerShell. Archived release reports and supplied DTSENC reference material retain their original terminology.

See [selectable Core bitrate](docs/core-bitrates.md) for half/full controls, achieved rates, allocation behavior and validation.

## Matroska workflow

Use `dtshdmaenc --gapless -i input.wav -o output.mka` for automatic exact-length FFmpeg playback. The native writer needs no external tool at encoding time.

The existing `python tools/mux_matroska.py -i output.dtshd -o output.mka` uses an installed FFmpeg to stream-copy the encoded audio. No external encoder is used. The container preserves encoded delay/padding; it does not infer original length. See [container interoperability](docs/container-interoperability.md).

## Expanded validation

See [architecture/feasibility assessment](docs/improvement-assessment.md) and [current validation](docs/validation.md). Run `tests/endurance.py --encoder build/release/dtshdmaenc.exe --ffmpeg path/to/ffmpeg.exe --dcadec path/to/dcadec.exe --work build/release/endurance-validation` for the optional long workloads.

Version 0.5 adds `gapless_playback` and `surround_presentations` to CTest. Run `python tests/gapless_endurance.py --encoder build/release/dtshdmaenc.exe --ffmpeg path/to/ffmpeg.exe --dcadec path/to/dcadec.exe --work build/release/gapless-endurance` for eight additional 60-second workloads. The secondary raw-stream validator also accepts `build/release/surround-validation`. Libdcadec CLI does not demux Matroska and is not claimed to apply gapless metadata.

## Reproduce the Windows x64 build

With MinGW-w64 UCRT64 and Ninja installed, select the compiler explicitly (adjust local paths):

```powershell
cmake -S . -B build/release -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=D:/msys64/ucrt64/bin/g++.exe -DBUILD_TESTING=ON -DFFMPEG_EXECUTABLE=D:/Software/FFmpeg/bin/ffmpeg.exe -DFFPROBE_EXECUTABLE=D:/Software/FFmpeg/bin/ffprobe.exe
cmake --build build/release
ctest --test-dir build/release --output-on-failure -j 2
python tests/preservation.py --baseline docs/history/0.4.0 --work build/release --output build/release/preservation.json
```

The preservation command consumes freshly regenerated fixtures from CTest and compares them to archived hashes; it never updates those hashes. Toolchain changes can change floating-point Core results and require their own validation. Identical source/build settings do not promise a byte-identical PE file across toolchain versions or link timestamps.

`tools/package_release.py --encoder build/release/dtshdmaenc.exe --output dist/dtshdmaenc-0.5.0-windows-x64.zip` packages the local release after current successful reports have been collected into `docs/`. It refuses a binary whose hash differs from the primary validation reports. It emits a source/executable manifest and ZIP checksum, and excludes the PDF, downloaded decoders and audio fixtures. Release packaging does not grant licenses or DTS certification.

## v0.6 investigation status

The requested PCM32 and 176.4/192 kHz expansion remains blocked, not released. Current capabilities above still describe v0.5.0. Executed decoder probes and the precise specification/interoperability constraints are recorded in [v0.6 findings](docs/v0.6-design.md). No new precision/rate profile or certification is claimed.
