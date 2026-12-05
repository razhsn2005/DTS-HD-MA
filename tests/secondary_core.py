"""Compare extracted Core and combined Core fallback using libdcadec itself.

Core is lossy; this checks equality within that external decoder, not equality
with source PCM or a promise of identical floating Core synthesis across decoders.
"""
import argparse,json,hashlib
from pathlib import Path
from roundtrip import run,sha
from file_io import fresh,write_text
from secondary_decoder import wav_pcm32


def main():
 p=argparse.ArgumentParser()
 for k in ('dcadec','work'):p.add_argument('--'+k,type=Path,required=True)
 a=p.parse_args();primary=json.loads((a.work/'report.json').read_text());assert primary['status']=='PASS'
 report={'status':'RUNNING','decoder_sha256':sha(a.dcadec),'shares_ancestry_with_ffmpeg':True,'cases':[]}
 try:
  for c in primary['cases']:
   d=a.work/c['name'];results=[]
   for source,label in [('core.dts','extracted'),('encoded.dtshd','fallback')]:
    out=fresh(d/('dcadec-core-'+label+'.wav'));r=run([a.dcadec,'-q','-c',d/source,out]);assert not r.stderr.strip(),r.stderr
    pcm,rate,ch=wav_pcm32(out);assert ch==6 and rate==c['rate'] and len(pcm)==c['decoded_samples']*6*4;results.append(pcm)
   assert results[0]==results[1]
   report['cases'].append({'name':c['name'],'decoded_samples':c['decoded_samples'],'channels':6,'extracted_equals_fallback':True,'pcm32_sha256':hashlib.sha256(results[0]).hexdigest()})
  report['status']='PASS'
 except Exception as e:report['status']='FAIL';report['error']=str(e);raise
 finally:write_text(a.work/'secondary-core-report.json',json.dumps(report,indent=2))
 print('PASS:',len(report['cases']),'libdcadec extracted-Core versus combined-fallback comparisons')
if __name__=='__main__':main()
