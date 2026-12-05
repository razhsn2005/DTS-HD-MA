"""Precision, RF64, Unicode and failure cleanup for the native gapless path."""
import argparse,json,struct,hashlib,math
from pathlib import Path
from roundtrip import run,wav_bytes,generate,sha
from file_io import fresh,write_bytes,write_text
from combined import rf64


def main():
 ap=argparse.ArgumentParser()
 for k in ('encoder','ffmpeg','work'):ap.add_argument('--'+k,type=Path,required=True)
 a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'cases':[],'checks':[]}
 try:
  for mode in ('ma','xll'):
   for mask in (3,1807,1599):
    ch=mask.bit_count();n=1025
    for floating in (False,True):
     label=f'{mode}-{mask}-'+('float' if floating else 'pcm32');d=a.work/label;d.mkdir(exist_ok=True)
     if floating:
      values=[-1.,1.,.5,-.5,2**-24,-2**-24,0.]
      samples=[values[i%len(values)] for i in range(n*ch)]
      def convert(x):return min(8388607,math.floor(x*8388608+.5) if x>=0 else math.ceil(x*8388608-.5))*256
      expected=struct.pack('<'+'i'*len(samples),*[convert(x) for x in samples])
     else:
      samples=[x*256 for x in generate('random',24,ch,n)];expected=struct.pack('<'+'i'*len(samples),*samples)
     w=d/'input.wav';write_bytes(w,wav_bytes(samples,32,44100,mask,floating=floating));o=fresh(d/'encoded.mka');run([a.encoder,'--mode',mode,'--gapless','-i',w,'-o',o,'--no-progress'])
     decoded=fresh(d/'decoded.s32');p=run([a.ffmpeg,'-v','error','-xerror','-i',o,'-c:a','pcm_s32le','-f','s32le',decoded]);assert not p.stderr.strip() and decoded.read_bytes()==expected
     alias=fresh(d/'pad.mka');run([a.encoder,'--mode',mode,'--gapless','--pad','-i',w,'-o',alias,'--no-progress']);assert alias.read_bytes()==o.read_bytes()
     report['cases'].append({'name':label,'decoded_samples':n,'channels':ch,'sample_values_compared':n*ch,'differing_samples':0,'automatic_trim':True,'float_conversion_only':floating,'pcm32_sha256':sha(decoded),'source_pcm32_sha256':hashlib.sha256(expected).hexdigest(),'pad_alias_identical':True})
  for mode in ('ma','xll'):
   d=a.work/(mode+'-Unicode-音声');d.mkdir(exist_ok=True);w=d/'آواز.wav';values=generate('random',24,2,513);data=wav_bytes(values,24,48000,3);write_bytes(w,rf64(data,513));o=fresh(d/'音声.mka');run([a.encoder,'--mode',mode,'--gapless','-i',w,'-o',o,'--no-progress']);decoded=fresh(d/'out.s32');run([a.ffmpeg,'-v','error','-xerror','-i',o,'-c:a','pcm_s32le','-f','s32le',decoded]);assert decoded.read_bytes()==struct.pack('<'+'i'*len(values),*[v*256 for v in values]);report['checks'].append({'name':mode+'-RF64-Unicode','status':'PASS'})
   for label,values,is_float in [('nonzero-low-bits',[0]*8192+[1,0],False),('nan',[0.]*8192+[float('nan'),0.],True),('out-of-range',[0.]*8192+[2.,0.],True)]:
    w=a.work/(mode+'-'+label+'.wav');write_bytes(w,wav_bytes(values,32,48000,3,floating=is_float));o=fresh(a.work/(mode+'-'+label+'.mka'));p=run([a.encoder,'--mode',mode,'--gapless','-i',w,'-o',o,'--no-progress'],False);assert p.returncode and not o.exists() and not Path(str(o)+'.dtsenc-work').exists();report['checks'].append({'name':mode+'-'+label,'status':'PASS','diagnostic':p.stderr.strip()})
  for mask in (1807,1599):
   w=a.work/f'ma-{mask}-pcm32/input.wav';o=fresh(a.work/f'core-{mask}.dts');p=run([a.encoder,'--mode','core','-i',w,'-o',o,'--no-progress']);assert 'DTS Core (lossy): 6 channels' in p.stdout and f'from {mask.bit_count()} input channels' in p.stdout and 'XLL unchanged' not in p.stdout;report['checks'].append({'name':f'core-{mask}-presentation-summary','status':'PASS'})
  report['status']='PASS'
 except Exception as e:report['status']='FAIL';report['error']=str(e);raise
 finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
 print('PASS:',len(report['cases']),'precision round trips;',len(report['checks']),'edge checks')
if __name__=='__main__':main()
