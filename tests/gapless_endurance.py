"""Long v0.5 gapless workloads. Primary PCM is never manually trimmed."""
import argparse,hashlib,json,struct,time
from pathlib import Path
from file_io import fresh,write_text
from roundtrip import run,sha,generate,wav_bytes,frame_samples
from secondary_decoder import wav_pcm32


def main():
 ap=argparse.ArgumentParser()
 for k in ('encoder','ffmpeg','dcadec','work'):ap.add_argument('--'+k,type=Path,required=True)
 a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'ffmpeg_sha256':sha(a.ffmpeg),'dcadec_sha256':sha(a.dcadec),'cases':[]}
 jobs=[(1807,r,16 if i%2==0 else 24,'ma','half') for i,r in enumerate((32000,44100,48000))]+[(1599,r,24 if i%2==0 else 16,'ma','full') for i,r in enumerate((32000,44100,48000))]+[(1599,96000,24,'xll',None),(4,48000,16,'xll',None)]
 try:
  for mask,rate,bits,mode,bitrate in jobs:
   ch=mask.bit_count();n=60*rate+1;f=(1024 if ch>2 else 512) if mode=='ma' else frame_samples(rate);delay=f if mode=='ma' else 0;prefix=f-480 if mode=='ma' else 0;t=((n+prefix+(1024 if mode=='ma' else 0)+f-1)//f)*f
   name=f'60s-{mode}-{ch}-{rate}-{bits}';d=a.work/name;d.mkdir(exist_ok=True)
   block=generate('random',bits,ch,4096);block[:ch]=[123+c for c in range(ch)]
   packed=wav_bytes(block,bits,rate,mask);header=bytearray(packed[:68]);data=packed[68:];step=bits//8
   struct.pack_into('<I',header,4,60+n*ch*step+(n*ch*step)%2);struct.pack_into('<I',header,64,n*ch*step)
   canonical=struct.pack('<'+'i'*len(block),*[v*(1<<(32-bits)) for v in block]);expected=hashlib.sha256();coded_expected=hashlib.sha256(bytes(delay*ch*4))
   w=d/'input.wav'
   with w.open('wb') as stream:
    stream.write(header)
    for pos in range(0,n,4096):
     count=min(4096,n-pos);stream.write(data[:count*ch*step]);expected.update(canonical[:count*ch*4]);coded_expected.update(canonical[:count*ch*4])
    if n*ch*step%2:stream.write(b'\0')
   coded_expected.update(bytes((t-delay-n)*ch*4))
   o=fresh(d/'encoded.mka');opts=['--mode',mode]+(['--bitrate',bitrate] if bitrate else [])
   start=time.perf_counter();log=run([a.encoder,*opts,'--gapless','-i',w,'-o',o,'--no-progress','--stats']).stdout;enc=time.perf_counter()-start
   decoded=fresh(d/'decoded.s32');start=time.perf_counter();p=run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode','-i',o,'-c:a','pcm_s32le','-f','s32le',decoded]);dec=time.perf_counter()-start
   assert not p.stderr.strip() and decoded.stat().st_size==n*ch*4 and sha(decoded)==expected.hexdigest()
   with decoded.open('rb') as stream:
    assert stream.read(ch*4)==canonical[:ch*4];stream.seek(-ch*4,2);assert stream.read()==canonical[((n-1)%4096)*ch*4:(((n-1)%4096)+1)*ch*4]
   raw=fresh(d/'encoded.dtshd');run([a.ffmpeg,'-v','error','-i',o,'-c:a','copy','-f','dts',raw])
   dw=fresh(d/'dcadec.wav');p=run([a.dcadec,'-q',raw,dw]);assert all('Stream with band CRC present (1)' in s for s in p.stderr.strip().splitlines())
   dc,r,c=wav_pcm32(dw);assert r==rate and c==ch and len(dc)==t*ch*4 and hashlib.sha256(dc).digest()==coded_expected.digest();del dc
   if mode=='ma':
    fallback=fresh(d/'fallback.s32');p=run([a.ffmpeg,'-v','error','-xerror','-core_only','1','-i',o,'-c:a','pcm_s32le','-f','s32le',fallback]);assert not p.stderr.strip() and fallback.stat().st_size==n*6*4
   report['cases'].append({'name':name,'mode':mode,'rate':rate,'channels':ch,'bits':bits,'bitrate':bitrate,'input_samples':n,'decoded_samples':n,'coded_samples':t,'delay_samples':delay,'padding_samples':t-delay-n,'sample_values_compared':n*ch,'differing_samples':0,'source_pcm32_sha256':expected.hexdigest(),'decoded_pcm32_sha256':sha(decoded),'encoded_sha256':sha(o),'automatic_trim':True,'libdcadec_coded_timeline_match':True,'libdcadec_gapless':False,'encode_seconds':enc,'encode_realtime_multiple':(n/rate)/enc,'decode_seconds':dec})
   write_text(a.work/'report.json',json.dumps(report,indent=2));print('PASS',name,flush=True)
  report['status']='PASS'
 except Exception as e:report['status']='FAIL';report['error']=str(e);raise
 finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
if __name__=='__main__':main()
