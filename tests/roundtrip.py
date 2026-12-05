"""External FFmpeg oracle; no local decoder is used to establish PCM equality."""
import argparse
import binascii
import hashlib
import json
import math
from pathlib import Path
from file_io import fresh, write_bytes, write_text
import random
import struct
import subprocess
import time

LAYOUTS = {"mono": 4, "stereo": 3, "2.1": 11, "3.0": 7, "quad": 51,
           "4.0": 263, "5.0(side)": 1543, "5.1(side)": 1551, "5.0": 55,
           "5.1": 63, "6.1": 1807, "7.1": 1599}
RATES = [8000, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000]
DECODED_LAYOUTS = {4:"mono",3:"stereo",11:"2.1",7:"3.0",51:"quad",263:"4.0",
                   1543:"5.0(side)",1551:"5.1(side)",55:"5.0",63:"5.1",1807:"6.1",1599:"7.1"}


def run(args, success=True):
    p = subprocess.run([str(x) for x in args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    if success and p.returncode:
        raise AssertionError(f"Command failed ({p.returncode}): {args}\n{p.stdout}\n{p.stderr}")
    return p


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def frame_samples(rate):
    clock = 44100 if rate in (22050, 44100, 88200) else 32000 if rate in (8000, 16000, 32000, 64000) else 48000
    return rate * 512 // clock


def wav_bytes(samples, bits, rate, mask, floating=False, extensible=True, valid=None, junk=False):
    channels = mask.bit_count()
    block = channels * (bits // 8)
    tag = 3 if floating else 1
    fmt = struct.pack("<HHIIHH", 0xfffe if extensible else tag, channels, rate, rate * block, block, bits)
    if extensible:
        fmt += struct.pack("<HHI", 22, valid or bits, mask)
        fmt += struct.pack("<I", tag) + bytes.fromhex("00001000800000aa00389b71")
    if floating:
        data = b"".join(struct.pack("<f", x) for x in samples)
    else:
        data = b"".join(int(x).to_bytes(bits // 8, "little", signed=True) for x in samples)
    def chunk(name, data):
        return name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) & 1)
    body = b"WAVE" + chunk(b"fmt ", fmt)
    if junk:
        body += chunk(b"JUNK", b"abc")
    body += chunk(b"data", data)
    return b"RIFF" + struct.pack("<I", len(body)) + body


class Reader:
    def __init__(self, data, pos=0):
        self.data, self.pos = data, pos

    def get(self, n):
        assert self.pos + n <= len(self.data) * 8
        value = 0
        for _ in range(n):
            value = value * 2 + ((self.data[self.pos // 8] >> (7 - self.pos % 8)) & 1)
            self.pos += 1
        return value


def inspect_stream(data, expected_ticks=512):
    """Independent structural checks and standard-library CRC, including band data.

    Decoder itself remains the external PCM oracle. This inspector intentionally
    only accepts the emitted single-asset/set/band profile, not arbitrary DTS.
    """
    offset, frames, regions = 0, 0, []
    while offset < len(data):
        assert offset % 4 == 0
        r = Reader(data[offset:])
        assert r.get(32) == 0x64582025
        r.get(8)
        assert r.get(2) == 0 and r.get(1) == 0
        hs, fs = r.get(8) + 1, r.get(16) + 1
        assert fs <= len(data) - offset and hs < fs and hs % 4 == 0 and fs % 4 == 0
        assert binascii.crc_hqx(data[offset+5:offset+hs], 0xffff) == 0
        regions.append((offset+5, offset+hs))
        assert r.get(1) == 1
        clock, ticks = r.get(2), 512 * (r.get(3) + 1)
        assert clock < 3 and ticks == expected_ticks
        assert r.get(1) == 0 and r.get(3) == 0 and r.get(3) == 0
        assert r.get(1) == 1 and r.get(8) == 1 and r.get(1) == 0
        assert r.get(16) + 1 == fs - hs
        xoff = offset + hs
        x = data[xoff:offset+fs]
        q = Reader(x)
        assert q.get(32) == 0x41a29547 and q.get(4) == 0
        xhs = q.get(8) + 1
        assert q.get(q.get(5) + 1) + 1 == len(x)
        assert q.get(4) == 0
        segments, samples = 1 << q.get(4), 1 << q.get(4)
        width = q.get(5) + 1
        assert q.get(2) == 1 and q.get(1) == 0
        assert binascii.crc_hqx(x[4:xhs], 0xffff) == 0
        regions.append((xoff+4,xoff+xhs))
        sub = Reader(x, xhs*8)
        subsize = sub.get(10) + 1
        assert binascii.crc_hqx(x[xhs:xhs+subsize], 0xffff) == 0
        regions.append((xoff+xhs,xoff+xhs+subsize))
        navstart = xhs+subsize
        nav = Reader(x, navstart*8)
        lengths = [nav.get(width) + 1 for _ in range(segments)]
        navend = (nav.pos+7)//8+2
        assert binascii.crc_hqx(x[navstart:navend], 0xffff) == 0
        regions.append((xoff+navstart,xoff+navend))
        pos = navend
        for length in lengths:
            assert pos+length <= len(x)
            assert binascii.crc_hqx(x[pos:pos+length], 0xffff) == 0
            regions.append((xoff+pos,xoff+pos+length))
            pos += length
        assert len(x)-pos < 4 and not any(x[pos:])
        assert samples <= 256 and segments * samples > 0
        offset += fs
        frames += 1
    assert offset == len(data) and frames
    return frames, regions


def generate(pattern, depth, channels, count):
    rng = random.Random(0xD7540000 + depth * 31 + channels)
    hi, lo = (1 << (depth-1))-1, -(1 << (depth-1))
    values = []
    for n in range(count):
        common = rng.randint(lo, hi)
        for c in range(channels):
            if pattern == "silence": x = 0
            elif pattern == "impulses": x = (hi if (n+c) % 2 else lo) if n in (0, 1, 255, 256, 511, 512, count-1) else 0
            elif pattern == "extremes": x = [lo, hi, -1, 0, 1, lo+1, hi-1][(n+c) % 7]
            elif pattern == "random": x = rng.randint(lo, hi)
            elif pattern == "correlated": x = common if c % 2 == 0 else -common-1
            elif pattern == "ramp": x = ((n * (c+1)*17) % 2048)-1024
            else: raise ValueError(pattern)
            values.append(x)
    return values


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--encoder", required=True)
    ap.add_argument("--ffmpeg", required=True)
    ap.add_argument("--ffprobe", required=True)
    ap.add_argument("--work", type=Path, required=True)
    args = ap.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    start = time.time()
    report = {"encoder_sha256": sha(args.encoder), "ffmpeg_sha256": sha(args.ffmpeg),
              "ffprobe_sha256": sha(args.ffprobe), "ffmpeg_version": run([args.ffmpeg,"-version"]).stdout,
              "cases": [], "negative_tests": [], "status": "RUNNING"}
    def save():
        write_text(args.work/"report.json",json.dumps(report,indent=2))
    def check(name, samples, bits, rate, mask, options=(), floating=False, **kw):
        folder = args.work/name
        folder.mkdir(exist_ok=True)
        wav, encoded, raw = folder/"input.wav", folder/"encoded.dtshd", folder/"decoded.s32"
        # Test-owned artifacts only; reruns never overwrite user paths.
        for p in (encoded,raw):
            fresh(p)
        write_bytes(wav,wav_bytes(samples,bits,rate,mask,floating=floating,**kw))
        result = run([args.encoder,"--mode","xll","-i",wav,"-o",encoded,*options])
        frames, regions = inspect_stream(encoded.read_bytes())
        probe = json.loads(run([args.ffprobe,"-v","error","-f","dts","-show_streams","-of","json",encoded]).stdout)
        stream = probe["streams"][0]
        assert stream["profile"] == "DTS-HD MA", stream
        assert int(stream["sample_rate"]) == rate and stream["channels"] == mask.bit_count(), stream
        assert stream.get("channel_layout") == DECODED_LAYOUTS[mask], stream
        result_decode = run([args.ffmpeg,"-v","error","-xerror","-err_detect","crccheck+explode","-f","dts","-i",encoded,
                            "-map","0:a:0","-c:a","pcm_s32le","-f","s32le",raw])
        assert not result_decode.stderr.strip(), result_decode.stderr
        if floating:
            expected=[]
            for value in samples:
                value=struct.unpack("<f",struct.pack("<f",value))[0]
                y=value*8388608
                y=math.floor(y+0.5) if y >= 0 else math.ceil(y-0.5)
                expected.append(min(8388607,y)*256)
        else:
            expected=[v * (1 << (32-bits)) for v in samples]
        # Final XLL padding is automatic; --pad remains a compatibility option.
        target=frames*frame_samples(rate)*mask.bit_count()
        expected.extend([0]*(target-len(expected)))
        data=raw.read_bytes()
        assert len(data)==len(expected)*4, (name,len(data),len(expected)*4)
        actual=[v[0] for v in struct.iter_unpack("<i",data)]
        differences=sum(a!=b for a,b in zip(actual,expected))
        if differences:
            i=next(i for i,(a,b) in enumerate(zip(actual,expected)) if a!=b)
            raise AssertionError((name,differences,"first",i,actual[i],expected[i]))
        entry={"name":name,"input_bits":bits,"float":floating,"rate":rate,"channels":mask.bit_count(),
               "wave_mask":mask,"profile":stream["profile"],"decoded_layout":stream.get("channel_layout"),
               "sample_values_compared":len(expected),"differing_samples":differences,"frames":frames,
               "bytes":encoded.stat().st_size,"input_sha256":sha(wav),"encoded_sha256":sha(encoded),
               "decoded_sha256":sha(raw),"encoder_log":result.stdout,"crc_regions":len(regions)}
        report["cases"].append(entry)
        if len(report["cases"])%20==0:
            print(f"{len(report['cases'])} external round trips passed",flush=True)
            save()
        return encoded, regions
    def reject(name, data, options=()):
        folder=args.work/("reject-"+name); folder.mkdir(exist_ok=True)
        wav, output=folder/"input.wav",folder/"invalid.dtshd"
        fresh(output)
        write_bytes(wav,data)
        r=run([args.encoder,"--mode","xll","-i",wav,"-o",output,*options],success=False)
        assert r.returncode and not output.exists() and not list(folder.glob("*.partial-*")), (name,r.stdout,r.stderr)
        report["negative_tests"].append({"name":name,"diagnostic":r.stderr.strip()})
    try:
        # Every advertised layout and native integer depth sees all six signal classes.
        for depth in (16,24):
            for layout,mask in LAYOUTS.items():
                for pattern in ("silence","impulses","extremes","random","correlated","ramp"):
                    samples=generate(pattern,depth,mask.bit_count(),1536)
                    check(f"{depth}-{layout}-{pattern}",samples,depth,48000,mask,junk=True)
        # Every rate at both depths, stereo and 7.1, with full-range random samples.
        for rate in RATES:
            for depth in (16,24):
                for layout in ("stereo","7.1"):
                    mask=LAYOUTS[layout]
                    check(f"rate-{rate}-{depth}-{layout}",generate("random",depth,mask.bit_count(),frame_samples(rate)*3),depth,rate,mask)
        # Force each fixed prediction order and both entropy paths where widths fit.
        for depth in (16,24):
            for order in range(4):
                for entropy in ("linear","rice"):
                    for pattern in ("ramp","silence"):
                        check(f"forced-{depth}-{order}-{entropy}-{pattern}",generate(pattern,depth,2,1536),depth,48000,3,
                              ("--predictor",str(order),"--entropy",entropy))
                check(f"extreme-rice-{depth}-{order}",generate("extremes",depth,2,1536),depth,48000,3,
                      ("--predictor",str(order),"--entropy","rice"))
        for layout in ("mono","7.1"):
            mask=LAYOUTS[layout]
            for pattern in ("silence","impulses","extremes","random","correlated","ramp"):
                samples=[v*256 for v in generate(pattern,24,mask.bit_count(),1536)]
                check(f"pcm32-{layout}-{pattern}",samples,32,48000,mask,valid=24)
        check("pcm32-plain",[v*256 for v in generate("random",24,2,1536)],32,48000,3,extensible=False)
        floats=[0.0,-0.0,-1.0,1.0,0.5,-0.5,2**-24,-2**-24,0.12345,-0.99999]
        for layout in ("mono","7.1"):
            mask=LAYOUTS[layout]
            check(f"float32-{layout}",[floats[i%len(floats)] for i in range(1536*mask.bit_count())],32,48000,mask,floating=True)
        for n in (1,511,513,1025):
            check(f"padded-{n}",generate("random",24,2,n),24,48000,3,("--pad",))
        check("single-frame",generate("extremes",16,1,512),16,48000,4,extensible=False)
        check("plain-7.1",generate("random",24,8,1024),24,48000,1599,("--layout","7.1"),extensible=False)
        encoded,regions=check("long-stream",generate("random",24,8,512*100),24,48000,1599)
        # Structural checker must catch a corruption in every kind of protected region.
        for start_region,end_region in regions[:6]:
            corrupt=bytearray(encoded.read_bytes()); corrupt[end_region-1]^=1
            try: inspect_stream(corrupt)
            except AssertionError: pass
            else: raise AssertionError("Inspector accepted corrupted CRC")
        valid=wav_bytes([0]*512,16,48000,4)
        check("automatic-partial",[1]*513,16,48000,4)
        reject("pcm32-low-bit",wav_bytes([1]*512,32,48000,4))
        for rate in (128000,176400,192000,12345):
            reject(f"unsupported-rate-{rate}",wav_bytes([0]*512,16,rate,4))
        for value in (float('nan'),float('inf'),-float('inf'),1.01,-1.01):
            reject(f"float-{value}",wav_bytes([value]*512,32,48000,4,floating=True))
        reject("ambiguous-layout",wav_bytes([0]*512*8,24,48000,1599,extensible=False))
        reject("layout-conflict",valid,("--layout","stereo"))
        reject("rate-conflict",valid,("--sample-rate","44100"))
        reject("truncated",valid[:-1])
        reject("not-wave",b"This is not a WAV file")
        reject("empty",wav_bytes([],16,48000,4))
        reject("unsupported-valid-bits",wav_bytes([0]*512,24,48000,4,valid=20))
        reject("bad-entropy",valid,("--entropy","oops"))
        reject("bad-predictor",valid,("--predictor","4"))
        reject("bad-guid",valid[:46]+b"BAD!"+valid[50:])
        # Later invalid PCM32 sample: no final/partial output must survive.
        reject("late-pcm32-low-bit",wav_bytes([0]*1024+[1]*512,32,48000,4))
        report["status"]="PASS"
    except Exception as exc:
        report["status"]="FAIL"; report["error"]=str(exc)
        raise
    finally:
        report["elapsed_seconds"]=round(time.time()-start,3)
        report["total_sample_values_compared"]=sum(c["sample_values_compared"] for c in report["cases"])
        save()
    print(f"PASS: {len(report['cases'])} round trips, {len(report['negative_tests'])} rejections; {report['total_sample_values_compared']} integer sample values, zero differences")


if __name__ == "__main__":
    main()
