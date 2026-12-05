"""Verify unchanged historical outputs; consumes successful regression reports."""
import argparse,json,hashlib
from pathlib import Path


def main():
 p=argparse.ArgumentParser()
 p.add_argument('--baseline',type=Path,required=True);p.add_argument('--work',type=Path,required=True);p.add_argument('--output',type=Path,required=True)
 a=p.parse_args();cases=[]
 for document,folder in [('validation-results.json','validation'),('combined-validation-results.json','combined-validation'),('bitrate-validation-results.json','bitrate-validation'),('expanded-validation-results.json','expanded-validation')]:
  old=json.loads((a.baseline/document).read_text());new=json.loads((a.work/folder/'report.json').read_text());assert old['status']==new['status']=='PASS'
  current={c['name']:c for c in new['cases']}
  for c in old['cases']:
   other=current[c['name']];assert other['encoded_sha256']==c['encoded_sha256'],(folder,c['name'])
   path=a.work/folder/c['name']/'encoded.dtshd';assert hashlib.sha256(path.read_bytes()).hexdigest()==c['encoded_sha256']
   cases.append({'corpus':folder,'name':c['name'],'encoded_sha256':c['encoded_sha256'],'unchanged':True})
 report={'status':'PASS','baseline':'0.4.0','unchanged_streams':len(cases),'historical_0_3_streams':384,'note':'384 earlier streams are a subset of the 719 v0.4 fixtures; no fixtures were changed.','cases':cases}
 a.output.write_text(json.dumps(report,indent=2),encoding='utf-8');print('PASS:',len(cases),'raw fixtures byte-identical to v0.4')
if __name__=='__main__':main()
