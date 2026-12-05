"""Measure two already-validated long gapless fixtures; compare output hashes."""
import argparse,json,time,platform
from pathlib import Path
from roundtrip import run,sha
from file_io import fresh,write_text


def main():
 p=argparse.ArgumentParser()
 for k in ('encoder','ffmpeg','work','output'):p.add_argument('--'+k,type=Path,required=True)
 a=p.parse_args();primary=json.loads((a.work/'report.json').read_text());assert primary['status']=='PASS'
 results=[]
 for name in ('60s-ma-8-48000-24','60s-xll-8-96000-24'):
  c=next(c for c in primary['cases'] if c['name']==name);d=a.work/name;out=fresh(d/'benchmark.mka');opts=['--mode',c['mode']]+(['--bitrate',c['bitrate']] if c['bitrate'] else [])
  start=time.perf_counter();log=run([a.encoder,*opts,'--gapless','--no-progress','--stats','-i',d/'input.wav','-o',out]);elapsed=time.perf_counter()-start;assert sha(out)==c['encoded_sha256']
  pcm=fresh(d/'benchmark.s32');start=time.perf_counter();r=run([a.ffmpeg,'-v','error','-xerror','-i',out,'-c:a','pcm_s32le','-f','s32le',pcm]);decode=time.perf_counter()-start;assert not r.stderr.strip() and sha(pcm)==c['source_pcm32_sha256']
  results.append({'name':name,'encode_seconds':elapsed,'encode_realtime_multiple':(c['input_samples']/c['rate'])/elapsed,'decode_seconds':decode,'encoded_bytes':out.stat().st_size,'byte_identical_to_validated_fixture':True,'pcm_sha256':sha(pcm),'encoder_stats':log.stdout});print('PASS',name,elapsed,decode,flush=True)
 report={'status':'PASS','encoder_sha256':sha(a.encoder),'ffmpeg_sha256':sha(a.ffmpeg),'platform':platform.platform(),'measurement':'One wall-clock run per existing endurance source; includes process startup and file I/O, not a controlled hardware benchmark','cases':results}
 write_text(a.output,json.dumps(report,indent=2))
if __name__=='__main__':main()
