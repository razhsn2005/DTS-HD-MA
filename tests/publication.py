"""Real Windows sharing lock: completed output survives a failed final rename."""
import argparse
import ctypes
from ctypes import wintypes
import json
from pathlib import Path
import subprocess
import time
from roundtrip import run, sha, wav_bytes


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--encoder',required=True,type=Path)
    ap.add_argument('--work',required=True,type=Path)
    args=ap.parse_args();args.work.mkdir(parents=True,exist_ok=True)
    source=args.work/'input.wav';expected=args.work/'expected.dtshd';dest=args.work/'locked.dtshd'
    stage=Path(str(dest)+'.dtsenc-work')/'stream'
    for p in (dest,expected,stage): p.unlink(missing_ok=True)
    if stage.parent.exists(): stage.parent.rmdir()
    source.write_bytes(wav_bytes([((i*17)%4096)-2048 for i in range(512000*2)],16,48000,3))
    run([args.encoder,'-i',source,'-o',expected,'--no-progress'])
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE];kernel.CloseHandle.restype=wintypes.BOOL
    process=subprocess.Popen([str(args.encoder.resolve()),'-i',str(source),'-o',str(dest),'--no-progress'],stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
    handle=None;invalid=ctypes.c_void_p(-1).value
    try:
        deadline=time.monotonic()+10
        while process.poll() is None and time.monotonic()<deadline:
            # Allow the encoder to continue writing, but deny file deletion/rename.
            h=kernel.CreateFileW(str(stage.resolve()),0x80000000,3,None,3,0x80,None)
            if h!=invalid: handle=h;break
            time.sleep(0.001)
        assert handle is not None,'Could not acquire staging-file lock before publication'
        stdout,stderr=process.communicate(timeout=60)
        assert process.returncode and 'temporary output preserved' in stderr,(stdout,stderr)
        assert 'sharing violation' in stderr,stderr
        assert not dest.exists() and stage.exists()
        assert stage.read_bytes()==expected.read_bytes(),'Completed staged bytes were lost or changed'
        report={'status':'PASS','encoder_sha256':sha(args.encoder),'tests':[
            {'name':'real-Windows-rename-lock','status':'PASS','diagnostic':stderr.strip()},
            {'name':'completed-staging-bytes-preserved','status':'PASS','sha256':sha(stage)}]}
        (args.work/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    finally:
        if handle is not None: kernel.CloseHandle(handle)
        if process.poll() is None: process.kill();process.wait()
    stage.unlink();stage.parent.rmdir()
    print('PASS: sharing-lock error reports preserved complete output; destination absent')


if __name__=='__main__':main()
