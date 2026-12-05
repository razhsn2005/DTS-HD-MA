"""Cross-check an existing successful corpus with the external libdcadec CLI.

This is a second binary, not a second independent decoder lineage.
"""
import argparse
import hashlib
import json
from pathlib import Path
from file_io import fresh, write_text
import struct
import subprocess
import shutil


def wav_pcm32(path):
    b=path.read_bytes()
    assert b[:4]==b"RIFF" and b[8:12]==b"WAVE"
    pos=12; fmt=None; pcm=None
    while pos+8 <= len(b):
        tag=b[pos:pos+4]; n=struct.unpack_from("<I",b,pos+4)[0]
        chunk=b[pos+8:pos+8+n]
        assert len(chunk)==n
        if tag==b"fmt ": fmt=chunk
        if tag==b"data": pcm=chunk
        pos+=8+n+(n&1)
    assert fmt is not None and pcm is not None
    tag,channels,rate,_,align,depth=struct.unpack_from("<HHIIHH",fmt)
    assert tag in (1,0xfffe) and depth in (16,24) and align==channels*depth//8
    if tag==0xfffe:
        assert fmt[24:40]==bytes.fromhex("0100000000001000800000aa00389b71")
    step=depth//8
    out=bytearray()
    for i in range(0,len(pcm),step):
        x=int.from_bytes(pcm[i:i+step],"little",signed=True)
        out.extend(struct.pack("<i",x*(1<<(32-depth))))
    return bytes(out),rate,channels


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--dcadec",required=True,type=Path)
    ap.add_argument("--work",required=True,type=Path)
    args=ap.parse_args()
    primary=json.loads((args.work/"report.json").read_text())
    assert primary["status"]=="PASS"
    report={"decoder":"libdcadec", "source_commit":"b93deed1a231dd6dd7e39b9fe7d2abe05aa00158",
            "sha256":hashlib.sha256(args.dcadec.read_bytes()).hexdigest(),
            "shares_ancestry_with_ffmpeg":True, "cases":[], "status":"RUNNING"}
    try:
        for case in primary["cases"]:
            folder=args.work/case["name"]
            output=folder/"dcadec.wav"
            fresh(output)
            source=folder/"encoded.dtshd"
            decode_output=output
            # Historical CLI uses narrow Windows argv. Verify identical stream
            # bytes under ASCII staging paths when the encoder test uses Unicode.
            if not str(source).isascii():
                staged=args.work/"dcadec-input.dtshd"
                shutil.copyfile(source,staged); source=staged
                decode_output=args.work/"dcadec-output.wav"
                fresh(decode_output)
            p=subprocess.run([str(args.dcadec.resolve()),"-q",str(source),str(decode_output)],capture_output=True,text=True)
            assert p.returncode==0, (case["name"],p.stderr)
            if decode_output!=output: shutil.copyfile(decode_output,output)
            # This historical implementation emits an informational warning for
            # any optional band CRC. Reject every other warning/error.
            diagnostics=p.stderr.strip().splitlines()
            assert all("Stream with band CRC present (1)" in s for s in diagnostics), p.stderr
            data,rate,channels=wav_pcm32(output)
            assert rate==case["rate"] and channels==case["channels"]
            expected=(folder/"decoded.s32").read_bytes()
            assert data==expected, case["name"]
            report["cases"].append({"name":case["name"],"sample_values_compared":len(data)//4,
                                    "differing_samples":0,"pcm32_sha256":hashlib.sha256(data).hexdigest(),
                                    "diagnostics":diagnostics})
        report["status"]="PASS"
    except Exception as exc:
        report["status"]="FAIL"; report["error"]=str(exc)
        raise
    finally:
        write_text(args.work/"secondary-report.json",json.dumps(report,indent=2))
    print(f"PASS: {len(report['cases'])} libdcadec cross-checks; zero differences")


if __name__=="__main__": main()
