"""Streaming endurance fixtures with independent PCM hashes and sample counts."""
import argparse,hashlib,json,struct,time
from pathlib import Path
from roundtrip import run,sha,generate,wav_bytes
from file_io import fresh,write_text
from secondary_decoder import wav_pcm32

def main():
 ap=argparse.ArgumentParser()
 for n in ('encoder','ffmpeg','dcadec','work'):ap.add_argument('--'+n,type=Path,required=True)
 a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'cases':[]}
 try:
  for name,seconds,rate,mask,mode,bitrate in [('120s-48k-7.1',120,48000,1599,'xll',None),('60s-96k-5.1',60,96000,63,'xll',None),('180s-44k-stereo-half',180,44100,3,'ma','half'),('180s-44k-stereo-full',180,44100,3,'ma','full')]:
   start=time.monotonic();d=a.work/name;d.mkdir(exist_ok=True);ch=mask.bit_count();n=seconds*rate+1
   # Repeated deterministic noise blocks, with a final partial block/sample.
   block=generate('random',24,ch,4096);packed=wav_bytes(block,24,rate,mask);header=bytearray(packed[:68]);data=packed[68:]
   assert header[60:64]==b'data'
   struct.pack_into('<I',header,4,60+n*ch*3+(n*ch*3)%2);struct.pack_into('<I',header,64,n*ch*3)
   canonical=struct.pack('<'+'i'*len(block),*[v*256 for v in block]);expected=hashlib.sha256()
   w=d/'input.wav'
   with w.open('wb') as f:
    f.write(header)
    for pos in range(0,n,4096):
     count=min(4096,n-pos);f.write(data[:count*ch*3]);expected.update(canonical[:count*ch*4])
    if n*ch*3%2:f.write(b'\0')
   o=fresh(d/'encoded.dtshd');opts=['--mode',mode]+(['--bitrate',bitrate] if bitrate else [])
   log=run([a.encoder,*opts,'-i',w,'-o',o,'--no-progress']).stdout
   fsize=1024 if rate==96000 else 512;delay=480 if mode=='ma' else 0;t=((n+(1024 if delay else 0)+fsize-1)//fsize)*fsize
   raw=fresh(d/'decoded.s32');run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode','-f','dts','-i',o,'-c:a','pcm_s32le','-f','s32le',raw]);assert raw.stat().st_size==t*ch*4
   actual=hashlib.sha256()
   with raw.open('rb') as f:
    assert f.read(delay*ch*4)==bytes(delay*ch*4)
    remaining=n*ch*4
    while remaining:
     b=f.read(min(1024*1024,remaining));assert b;actual.update(b);remaining-=len(b)
    tail=f.read();assert tail==bytes((t-n-delay)*ch*4)
   assert actual.digest()==expected.digest()
   dw=fresh(d/'dcadec.wav');r=run([a.dcadec,'-q',o,dw]);assert all('Stream with band CRC present (1)' in line for line in r.stderr.strip().splitlines())
   dc,dr,dcch=wav_pcm32(dw);assert dr==rate and dcch==ch and len(dc)==raw.stat().st_size
   assert hashlib.sha256(dc).hexdigest()==sha(raw);del dc
   report['cases'].append({'name':name,'rate':rate,'channels':ch,'bits':24,'mode':mode,'bitrate':bitrate,'input_samples':n,'decoded_samples':t,'padding_samples':t-n-delay,'delay_samples':delay,'sample_values_compared':t*ch,'differing_samples':0,'source_sha256':expected.hexdigest(),'trimmed_sha256':actual.hexdigest(),'decoded_sha256':sha(raw),'secondary_decoder_match':True,'elapsed_seconds':time.monotonic()-start})
   write_text(a.work/'report.json',json.dumps(report,indent=2));print('PASS',name,flush=True)
  report['status']='PASS'
 finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
if __name__=='__main__':main()
