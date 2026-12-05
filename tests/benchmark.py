"""Repeatable throughput measurement, separate from correctness evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time
from roundtrip import generate, wav_bytes


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--encoder",required=True,type=Path)
    ap.add_argument("--work",required=True,type=Path)
    args=ap.parse_args(); args.work.mkdir(parents=True,exist_ok=True)
    report={"encoder_sha256":hashlib.sha256(args.encoder.read_bytes()).hexdigest(),"cases":[]}
    for pattern in ("random","ramp"):
        n=512*938; duration=n/48000
        wav=args.work/(pattern+".wav")
        wav.write_bytes(wav_bytes(generate(pattern,24,8,n),24,48000,1599))
        for setting,options in (("auto",[]),("linear0",["--predictor","0","--entropy","linear"])):
            timings=[]
            for repeat in range(3):
                output=args.work/f"{pattern}-{setting}.dtshd"
                output.unlink(missing_ok=True)
                start=time.perf_counter()
                p=subprocess.run([str(args.encoder.resolve()),"--mode","xll","-i",str(wav),"-o",str(output),*options],capture_output=True,text=True)
                assert not p.returncode,p.stderr
                timings.append(time.perf_counter()-start)
            median=sorted(timings)[1]
            report["cases"].append({"pattern":pattern,"settings":setting,"channels":8,"rate":48000,"depth":24,
                                    "audio_seconds":duration,"wall_seconds":timings,"median_seconds":median,
                                    "realtime_factor":duration/median,"output_bytes":output.stat().st_size,
                                    "encoded_sha256":hashlib.sha256(output.read_bytes()).hexdigest()})
    (args.work/"benchmark.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))


if __name__=="__main__": main()
