"""Mux elementary DTS into Matroska using FFmpeg stream-copy (no re-encoding).

The original PCM length cannot be inferred from raw DTS. Delay and padding are
preserved; this tool does not claim sample-exact original-duration trimming.
For source-exact playback use dtshdmaenc --gapless -i input.wav -o output.mka.
"""
import argparse
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

def sharing_retry(operation):
    # Antivirus/indexer handles can briefly deny rename or cleanup on Windows.
    # Never replace an existing destination and never discard a completed file.
    for attempt in range(41):
        try: return operation()
        except PermissionError:
            if attempt==40: raise
            time.sleep(.05)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('-i','--input',required=True,type=Path)
    ap.add_argument('-o','--output',required=True,type=Path)
    ap.add_argument('--ffmpeg',default='ffmpeg')
    a=ap.parse_args()
    if a.output.exists(): ap.error('output already exists')
    if not a.input.is_file(): ap.error('input must be an existing raw DTS file')
    executable=shutil.which(a.ffmpeg)
    if not executable: ap.error('FFmpeg executable not found')
    stage=Path(tempfile.mkdtemp(prefix=a.output.name+'.mux-',dir=a.output.resolve().parent))
    temporary=stage/'stream.mka'
    complete=False
    try:
        subprocess.run([executable,'-v','error','-xerror','-nostdin','-n','-f','dts','-i',str(a.input.resolve()),
                        '-map','0:a:0','-c:a','copy','-f','matroska',str(temporary)],check=True)
        complete=True
        # Windows rename refuses a destination created while FFmpeg was running.
        if a.output.exists(): raise FileExistsError('output appeared during muxing')
        sharing_retry(lambda: temporary.rename(a.output.resolve()))
        print('Matroska stream-copy complete. Encoded delay/padding are retained; no original-length trimming was applied.')
    except Exception:
        if complete: print('Completed Matroska retained at:',temporary)
        raise
    finally:
        if not complete and temporary.exists(): sharing_retry(temporary.unlink)
        if not temporary.exists(): sharing_retry(stage.rmdir)

if __name__=='__main__':main()
