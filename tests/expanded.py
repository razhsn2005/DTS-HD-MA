"""Expanded native Core profiles, automatic XLL tails and Matroska interoperability."""
import argparse,hashlib,json,struct,subprocess,sys,math
from pathlib import Path
from file_io import fresh,write_bytes,write_text
from roundtrip import run,sha,generate,wav_bytes,Reader,inspect_stream,LAYOUTS,DECODED_LAYOUTS,RATES,frame_samples

def main():
 ap=argparse.ArgumentParser()
 for n in ('encoder','ffmpeg','ffprobe','work'):ap.add_argument('--'+n,required=True,type=Path)
 a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'cases':[],'checks':[]}
 def decode(src,dest,core=False,container=False):
  r=run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode',*(['-core_only','1'] if core else []),*([] if container else ['-f','dts']),'-i',src,'-c:a','pcm_s32le','-f','s32le',fresh(dest)])
  assert not r.stderr.strip(),r.stderr
  return dest.read_bytes()
 def probe(src,raw=True,core=False):
  return json.loads(run([a.ffprobe,'-v','error',*(['-core_only','1'] if core else []),*(['-f','dts'] if raw else []),'-i',src,'-show_streams','-show_format','-of','json']).stdout)
 def check(name,rate,mask,bits,pcm,mode='ma',bitrate='half',mux=False):
  d=a.work/name;d.mkdir(exist_ok=True);w=d/'input.wav';o=fresh(d/'encoded.dtshd');write_bytes(w,wav_bytes(pcm,bits,rate,mask))
  ch=mask.bit_count();f=(1024 if ch>2 else 512) if mode=='ma' else frame_samples(rate);n=len(pcm)//ch;delay=480 if mode=='ma' else 0
  t=((n+(1024 if mode=='ma' else 0)+f-1)//f)*f;opts=['--mode',mode]+(['--bitrate',bitrate] if mode=='ma' else [])
  enc=run([a.encoder,*opts,'-i',w,'-o',o,'--no-progress']);assert f'padding_samples={t-n-delay}' in enc.stdout
  expected=struct.pack('<'+'i'*(t*ch),*([0]*(delay*ch)+[x*(1<<(32-bits)) for x in pcm]+[0]*((t-n-delay)*ch)))
  actual=decode(o,d/'decoded.s32');assert actual==expected,name
  source=struct.pack('<'+'i'*len(pcm),*[x*(1<<(32-bits)) for x in pcm]);trimmed=actual[delay*ch*4:(delay+n)*ch*4]
  assert hashlib.sha256(source).digest()==hashlib.sha256(trimmed).digest()
  meta=probe(o)['streams'][0];assert meta['profile']=='DTS-HD MA' and meta['channel_layout']==DECODED_LAYOUTS[mask] and int(meta['sample_rate'])==rate
  if mode=='ma':
   raw=fresh(d/'core.dts');run([a.encoder,'--extract-core','-i',o,'-o',raw,'--no-progress']);data=raw.read_bytes();pos=0;frames=0
   size=(1509750*f//(8*rate)) if bitrate=='full' else (768000*f//(16*rate)*2)
   amode={4:0,3:2,11:2,7:5,263:7,51:8,1543:9,1551:9,55:9,63:9}[mask]
   while pos<len(data):
    r=Reader(data[pos:]);assert r.get(32)==0x7ffe8001;r.get(7);assert (r.get(7)+1)*32==f;assert r.get(14)+1==size
    assert r.get(6)==amode and r.get(4)=={32000:3,44100:8,48000:13}[rate] and r.get(5)==(24 if bitrate=='full' else 15)
    pos+=size;frames+=1
   assert pos==len(data) and frames*f==t
   c=fresh(d/'standalone.dts');run([a.encoder,'--mode','core','--bitrate',bitrate,'-i',w,'-o',c,'--no-progress']);assert c.read_bytes()==data
   ff=fresh(d/'ffmpeg.dts');run([a.ffmpeg,'-v','error','-f','dts','-i',o,'-c:a','copy','-bsf:a','dca_core','-f','dts',ff]);assert ff.read_bytes()==data
   corepcm=decode(raw,d/'core.s32');assert decode(o,d/'fallback.s32',True)==corepcm and len(corepcm)==len(expected)
   if '-isolated-' in name:
    active=int(name.rsplit('-',1)[1]);values=list(struct.iter_unpack('<i',corepcm))
    for c in range(ch):
     energy=sum(abs(values[i][0]) for i in range(c,len(values),ch))
     assert (energy>0)==(c==active),(name,c,energy)
   coremeta=probe(raw)['streams'][0];assert coremeta['channels']==ch and int(coremeta['sample_rate'])==rate
   corelayout={51:'quad(side)',55:'5.0(side)',63:'5.1(side)'}.get(mask,DECODED_LAYOUTS[mask]);assert coremeta['channel_layout']==corelayout,(name,coremeta)
  else:
   inspect_stream(o.read_bytes());alias=fresh(d/'pad.dtshd');run([a.encoder,*opts,'--pad','-i',w,'-o',alias,'--no-progress']);assert alias.read_bytes()==o.read_bytes()
  if mux:
   m=fresh(d/'container.mka');run([sys.executable,Path(__file__).resolve().parents[1]/'tools/mux_matroska.py','--ffmpeg',a.ffmpeg,'-i',o,'-o',m])
   mm=probe(m,False);ms=mm['streams'][0];assert ms['codec_name']=='dts' and ms['profile']=='DTS-HD MA' and ms['channel_layout']==meta['channel_layout'] and int(ms['sample_rate'])==rate and ms['channels']==ch
   assert decode(m,d/'container.s32',container=True)==actual
   assert abs(float(mm['format']['duration'])-t/rate)<.003,(name,mm['format'])
   remux=fresh(d/'demux.dtshd');run([a.ffmpeg,'-v','error','-i',m,'-c:a','copy','-f','dts',remux]);assert remux.read_bytes()==o.read_bytes()
   if mode=='ma':assert decode(m,d/'container-core.s32',True,True)==corepcm
   r=run([sys.executable,Path(__file__).resolve().parents[1]/'tools/mux_matroska.py','--ffmpeg',a.ffmpeg,'-i',o,'-o',m],False);assert r.returncode
   report['checks'].append({'name':name+'-Matroska','codec':'dts','profile':ms['profile'],'duration_seconds':mm['format']['duration'],'original_duration_seconds':n/rate,'decoded_samples':t,'raw_payload_preserved':True,'automatic_trim':False})
  report['cases'].append({'name':name,'rate':rate,'channels':ch,'bits':bits,'wave_mask':mask,'mode':mode,'bitrate':bitrate if mode=='ma' else None,'input_samples':n,'decoded_samples':t,'delay_samples':delay,'padding_samples':t-n-delay,'sample_values_compared':t*ch,'differing_samples':0,'source_pcm32_sha256':hashlib.sha256(source).hexdigest(),'trimmed_pcm32_sha256':hashlib.sha256(trimmed).hexdigest(),'encoded_sha256':sha(o),'pcm32_sha256':sha(d/'decoded.s32')})
  write_text(a.work/'report.json',json.dumps(report,indent=2))
 try:
  for layout,mask in LAYOUTS.items():
   if layout in ('6.1','7.1'):continue
   ch=mask.bit_count()
   for rate in (32000,44100,48000):
    for bits in (16,24):
     for bitrate in ('half','full'):
      # A distinct sinusoid in each channel exposes channel swaps in lossless checks.
      pcm=[round(((1<<(bits-1))-1)*.5*math.sin(2*math.pi*(c+1)*137*i/rate)) for i in range(2049) for c in range(ch)]
      check(f'{layout}-{rate}-{bits}-{bitrate}',rate,mask,bits,pcm,bitrate=bitrate,mux=(rate==48000 and bits==24 and bitrate=='full'))
   for pattern in ('silence','impulses','random','ramp','extremes','correlated'):
    for bitrate in ('half','full'):
     check(f'{layout}-{pattern}-{bitrate}',48000,mask,24,generate(pattern,24,ch,2049),bitrate=bitrate)
   for active in range(ch):
    pcm=[round(1000000*math.sin(2*math.pi*137*i/48000)) if c==active else 0 for i in range(2049) for c in range(ch)]
    check(f'{layout}-isolated-{active}',48000,mask,24,pcm)
  for rate in RATES:
   f=frame_samples(rate)
   for n in (1,f-1,f,f+1,2*f+17):
    check(f'auto-{rate}-{n}',rate,3,24,generate('random',24,2,n),mode='xll',mux=(n==f+1))
  report['status']='PASS'
 finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
 print('PASS:',len(report['cases']),'expanded/padding cases;',len(report['checks']),'Matroska cases')
if __name__=='__main__':main()
