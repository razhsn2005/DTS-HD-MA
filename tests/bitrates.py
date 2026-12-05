"""Selectable Core budgets: external decode, exact MA, payload and alias checks."""
import argparse,json,struct
from pathlib import Path
from file_io import fresh,write_bytes,write_text
from roundtrip import run,sha,generate,wav_bytes,Reader,inspect_stream

def main():
 ap=argparse.ArgumentParser()
 for n in ('encoder','ffmpeg','work'):ap.add_argument('--'+n,type=Path,required=True)
 a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'cases':[]}
 def decode(p,out,core=False):
  r=run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode',*(['-core_only','1'] if core else []),'-f','dts','-i',p,'-c:a','pcm_s32le','-f','s32le',fresh(out)])
  assert not r.stderr.strip(),r.stderr
  return out.read_bytes()
 try:
  for rate,mask in [(44100,3),(48000,3),(48000,1551)]:
   ch=mask.bit_count();f=1024 if ch==6 else 512;n=2*f+1;t=((n+1024+f-1)//f)*f
   for bits in (16,24):
    for pattern in ('silence','impulses','extremes','random','correlated'):
     pcm=generate(pattern,bits,ch,n);core_pcm=[];payloads=[];extensions=[]
     for setting in ('half','full'):
      name=f'{rate}-{ch}-{bits}-{pattern}-{setting}';d=a.work/name;d.mkdir(exist_ok=True)
      wav=d/'input.wav';write_bytes(wav,wav_bytes(pcm,bits,rate,mask))
      enc=fresh(d/'encoded.dtshd');raw=fresh(d/'core.dts')
      run([a.encoder,'--mode','ma','--bitrate',setting,'-i',wav,'-o',enc,'--no-progress'])
      run([a.encoder,'--mode','core','--bitrate',setting,'-i',wav,'-o',raw,'--no-progress'])
      expected_size=1509750*f//(8*rate) if setting=='full' else 768000*f//(16*rate)*2
      data=enc.read_bytes();pos=0;cores=bytearray();ext=bytearray();count=0
      while pos<len(data):
       assert pos%4==0;r=Reader(data[pos:]);assert r.get(32)==0x7ffe8001
       r.get(7);assert (r.get(7)+1)*32==f;size=r.get(14)+1;assert size==expected_size
       r.get(10);assert r.get(5)==(24 if setting=='full' else 15)
       cores+=data[pos:pos+size];pos+=size
       padding=(-pos)%4;assert data[pos:pos+padding]==bytes(padding);pos+=padding
       r=Reader(data[pos:]);assert r.get(32)==0x64582025;r.get(11);r.get(8);es=r.get(16)+1
       ext+=data[pos:pos+es];pos+=es;count+=1
      assert inspect_stream(ext,f)[0]==count==t//f
      assert raw.read_bytes()==cores
      extracted=fresh(d/'extracted.dts');run([a.encoder,'--extract-core','-i',enc,'-o',extracted,'--no-progress']);assert extracted.read_bytes()==cores
      ff=fresh(d/'ffmpeg.dts');run([a.ffmpeg,'-v','error','-f','dts','-i',enc,'-c:a','copy','-bsf:a','dca_core','-f','dts',ff]);assert ff.read_bytes()==cores
      actual=decode(enc,d/'decoded.s32');expected=[0]*(480*ch)+[x*(1<<(32-bits)) for x in pcm]+[0]*((t-n-480)*ch)
      assert actual==struct.pack('<'+'i'*len(expected),*expected)
      fallback=decode(raw,d/'core.s32');assert len(fallback)==len(actual)
      assert decode(enc,d/'fallback.s32',True)==fallback
      core_pcm.append(fallback);payloads.append(bytes(cores));extensions.append(bytes(ext))
      alias=fresh(d/'alias.dts');run([a.encoder,'--mode','core','-hb' if setting=='half' else '-fb','-i',wav,'-o',alias,'--no-progress']);assert alias.read_bytes()==cores
      report['cases'].append({'name':name,'rate':rate,'channels':ch,'bits':bits,'setting':setting,'frame_bytes':size,'actual_bps':size*8*rate/f,'sample_values_compared':len(expected),'differing_samples':0,'encoded_sha256':sha(enc),'pcm32_sha256':sha(d/'decoded.s32')})
     assert extensions[0]==extensions[1], 'Core selection changed XLL'
     if pattern=='random':assert core_pcm[0]!=core_pcm[1] and payloads[0][16:512]!=payloads[1][16:512], 'No actual coding change'
  for options in [('--bitrate','bad'),('--mode','xll','-hb'),('-hb','-fb'),('--extract-core','-fb')]:
   out=fresh(a.work/'rejected.dts');r=run([a.encoder,'-i',wav,'-o',out,*options],False);assert r.returncode and not out.exists()
  report['status']='PASS'
 finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
 print(f"PASS: {len(report['cases'])} bitrate cases; MA exact, Core payload changes, aliases equal")
if __name__=='__main__':main()
