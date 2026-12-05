"""Collect successful local validation results and write the release summary.

Run CTest, both endurance scripts, gapless_edges and the secondary decoder scripts
first. This does not turn missing/failed tests into successful results.
"""
import argparse,json,hashlib,shutil,datetime
from pathlib import Path


def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
 p=argparse.ArgumentParser()
 p.add_argument('--work',type=Path,required=True);p.add_argument('--encoder',type=Path,required=True)
 a=p.parse_args();root=Path(__file__).resolve().parents[1];docs=root/'docs';enc=sha(a.encoder)
 primary={'validation':'validation-results','combined-validation':'combined-validation-results','bitrate-validation':'bitrate-validation-results','expanded-validation':'expanded-validation-results','surround-validation':'surround-validation-results','gapless-validation':'gapless-validation-results','endurance-validation':'endurance-validation-results','gapless-endurance':'gapless-endurance-results','gapless-edges':'gapless-edge-results'}
 secondary={'validation':'secondary-validation-results','combined-validation':'combined-secondary-validation-results','bitrate-validation':'bitrate-secondary-validation-results','expanded-validation':'expanded-secondary-validation-results','surround-validation':'surround-secondary-validation-results','gapless-validation':'gapless-secondary-validation-results'}
 summary={'status':'PASS','version':'0.5.0','created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'encoder_sha256':enc,'suites':{},'corpora':{}}
 for folder,name in primary.items():
  path=a.work/folder/'report.json';r=json.loads(path.read_text());assert r['status']=='PASS' and r['encoder_sha256']==enc,folder
  shutil.copyfile(path,docs/(name+'.json'));summary['corpora'][folder]={'cases':len(r['cases']),'sample_values_compared':sum(c['sample_values_compared'] for c in r['cases']),'report':name+'.json'}
 for folder,name in secondary.items():
  path=a.work/folder/'secondary-report.json';r=json.loads(path.read_text());assert r['status']=='PASS',folder
  primary_report=json.loads((a.work/folder/'report.json').read_text());assert [c['name'] for c in r['cases']]==[c['name'] for c in primary_report['cases']]
  # Tie decoder results to the current FFmpeg PCM artifact by its hash.
  for c in r['cases']:
   expected=a.work/folder/c['name']/('coded.s32' if folder=='gapless-validation' else 'decoded.s32')
   assert sha(expected)==c['pcm32_sha256'],(folder,c['name'])
  shutil.copyfile(path,docs/(name+'.json'))
 core=a.work/'surround-validation/secondary-core-report.json'
 core_report=json.loads(core.read_text());assert core_report['status']=='PASS'
 assert len(core_report['cases'])==summary['corpora']['surround-validation']['cases']
 shutil.copyfile(core,docs/'surround-core-secondary-results.json')
 log=a.work/'Testing/Temporary/LastTest.log';text=log.read_text();assert text.count('Test Passed.')==9 and 'Test Failed.' not in text
 shutil.copyfile(log,docs/'v0.5-ctest.log')
 for name in ('bitstream_invariants','combined_roundtrip','selectable_bitrates','expanded_profiles','surround_presentations','gapless_playback','cli_edges','output_publication','independent_roundtrip'):summary['suites'][name]='PASS'
 for src,dest in [('cli-edges/edge-report.json','cli-validation-results.json'),('publication-validation/report.json','publication-validation-results.json')]:
  r=json.loads((a.work/src).read_text());assert r['status']=='PASS';shutil.copyfile(a.work/src,docs/dest)
 preserved=json.loads((docs/'v0.5-preservation-results.json').read_text());assert preserved['status']=='PASS' and preserved['unchanged_streams']==719
 summary['historical_fixtures_byte_identical']=719;summary['required_384_subset_preserved']=True
 summary['total_primary_cases']=sum(c['cases'] for c in summary['corpora'].values());summary['total_primary_sample_values']=sum(c['sample_values_compared'] for c in summary['corpora'].values())
 summary['automatic_gapless_cases']=sum(summary['corpora'][k]['cases'] for k in ('gapless-validation','gapless-endurance','gapless-edges'))
 summary['zero_differing_sample_values']=True;summary['secondary_scope']='All main raw coded timelines; libdcadec CLI does not apply container trim metadata. Extra precision/operational cases use FFmpeg.'
 (docs/'v0.5-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
 print('PASS collected',summary['total_primary_cases'],'primary cases;',summary['total_primary_sample_values'],'sample values;',summary['automatic_gapless_cases'],'automatic gapless cases')
if __name__=='__main__':main()
