# dtshdmaenc 0.5.0

Native C++20 Windows x64 **DTS-HD Master Audio + DTS Core** encoder. Produces lossless XLL with an independently extractable DTS Core fallback.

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

## Core bitrates

The Core rates are ~768kb/s for half-rate and ~1.5Mb/s for full-rate.

## P.S.

Use `dtshdmaenc --gapless -i input.wav -o output.mka` to output .mka (Matroska audio) files.

## P.P.S

DTS:X is not supported as of now.
