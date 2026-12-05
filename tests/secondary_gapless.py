"""libdcadec validation of raw packets demuxed from successful gapless cases.

The CLI does not parse Matroska. This explicitly verifies the entire coded
padded timeline, not automatic gapless playback (tested by gapless.py/FFmpeg).
"""
import argparse,hashlib,json
from pathlib import Path
from roundtrip import run,sha
from file_io import fresh,write_text
from secondary_decoder import wav_pcm32


def main():
 p=argparse.ArgumentParser()
 for k in ('dcadec','work'):p.add_argument('--'+k,type=Path,required=True)
 a=p.parse_args();primary=json.loads((a.work/'report.json').read_text());assert primary['status']=='PASS'
 report={'status':'RUNNING','decoder':'libdcadec','decoder_sha256':sha(a.dcadec),'shares_ancestry_with_ffmpeg':True,'automatic_trim':False,'comparison':'Complete coded timeline, including all delay and padding','cases':[]}
 try:
  for c in primary['cases']:
   d=a.work/c['name'];w=fresh(d/'dcadec.wav');r=run([a.dcadec,'-q',d/'encoded.dtshd',w]);assert all('Stream with band CRC present (1)' in line for line in r.stderr.strip().splitlines())
   pcm,rate,ch=wav_pcm32(w);expected=(d/'coded.s32').read_bytes();assert rate==c['rate'] and ch==c['channels'] and pcm==expected
   report['cases'].append({'name':c['name'],'coded_samples':len(pcm)//(4*ch),'sample_values_compared':len(pcm)//4,'differing_samples':0,'pcm32_sha256':hashlib.sha256(pcm).hexdigest()})
  report['status']='PASS'
 except Exception as e:report['status']='FAIL';report['error']=str(e);raise
 finally:write_text(a.work/'secondary-report.json',json.dumps(report,indent=2))
 print('PASS:',len(report['cases']),'libdcadec coded-timeline checks (not container trimming)')
if __name__=='__main__':main()
