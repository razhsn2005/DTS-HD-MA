"""Input validation, Windows Unicode paths, and no-clobber behavior."""
import argparse
import json
from pathlib import Path
import struct
import subprocess
from roundtrip import wav_bytes


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--encoder",required=True,type=Path)
    ap.add_argument("--work",required=True,type=Path)
    args=ap.parse_args(); args.work.mkdir(parents=True,exist_ok=True)
    valid=wav_bytes([0]*512,16,48000,4)
    results=[]
    def check(name,data,good=False):
        folder=args.work/name; folder.mkdir(exist_ok=True)
        wav=folder/"input.wav"; output=folder/"output.dtshd"
        output.unlink(missing_ok=True); wav.write_bytes(data)
        p=subprocess.run([str(args.encoder.resolve()),"--mode","xll","-i",str(wav),"-o",str(output)],capture_output=True,text=True)
        assert (p.returncode==0)==good,(name,p.stderr)
        assert output.exists()==good
        assert not list(folder.glob("*.partial-*"))
        assert not list(folder.glob("*.dtsenc-work"))
        results.append({"name":name,"status":"PASS","diagnostic":p.stderr.strip()})
        return wav,output
    wav,output=check("Unicode-音声-آواز",valid,True)
    original=output.read_bytes()
    p=subprocess.run([str(args.encoder.resolve()),"--mode","xll","-i",str(wav),"-o",str(output)],capture_output=True,text=True)
    assert p.returncode and output.read_bytes()==original
    results.append({"name":"existing-output-unchanged","status":"PASS"})
    p=subprocess.run([str(args.encoder.resolve()),"--mode","xll","-i",str(wav),"-o",str(wav)],capture_output=True,text=True)
    assert p.returncode and wav.read_bytes()==valid
    results.append({"name":"input-cannot-be-output","status":"PASS"})
    def patched(offset,value):
        b=bytearray(valid); b[offset:offset+len(value)]=value; return b
    check("bad-block-align",patched(32,struct.pack("<H",4)))
    check("bad-byte-rate",patched(28,struct.pack("<I",1)))
    check("bad-channel-count",patched(22,struct.pack("<H",9)))
    check("bad-mask",patched(40,struct.pack("<I",3)))
    check("bad-riff-size",patched(4,struct.pack("<I",0xffffffff)))
    check("bad-chunk-size",patched(16,struct.pack("<I",0xffffffff)))
    check("RF64",patched(0,b"RF64"))
    check("RIFX",patched(0,b"RIFX"))
    check("missing-data",valid[:60][:4]+struct.pack("<I",52)+valid[8:60])
    extra=b"data"+struct.pack("<I",2)+b"\0\0"
    duplicate=bytearray(valid+extra); struct.pack_into("<I",duplicate,4,len(duplicate)-8)
    check("duplicate-data",duplicate)
    # fmt is 40 bytes, with an 8-byte chunk header; data may legally precede fmt.
    reordered=b"RIFF"+valid[4:12]+valid[60:]+valid[12:60]
    check("data-before-fmt",reordered,True)
    (args.work/"edge-report.json").write_text(json.dumps({"status":"PASS","cases":results},indent=2),encoding="utf-8")
    print(f"PASS: {len(results)} CLI/input cases")


if __name__=="__main__": main()
