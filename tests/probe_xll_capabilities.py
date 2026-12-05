"""Decoder capability probes, NOT new encoding profiles or conformance fixtures.

CRC-correct header variants isolate decoder restrictions. High-rate variants do
not include a complete two-band payload and must never be distributed as audio.
"""
import argparse,binascii,hashlib,json,struct
from pathlib import Path
from roundtrip import run,wav_bytes,Reader,sha
from file_io import fresh,write_bytes,write_text
from secondary_decoder import wav_pcm32

def patch(b,pos,width,value):
 for i in range(width):
  k=pos+i;m=1<<(7-k%8);b[k//8]=(b[k//8]&~m)|(((value>>(width-i-1))&1)<<(7-k%8))

def crc(b,start,end):
 b[end-2:end]=binascii.crc_hqx(b[start:end-2],0xffff).to_bytes(2,'big')
 assert binascii.crc_hqx(b[start:end],0xffff)==0

def main():
 p=argparse.ArgumentParser()
 for k in ('encoder','ffmpeg','dcadec','work'):p.add_argument('--'+k,type=Path,required=True)
 a=p.parse_args();a.work.mkdir(parents=True,exist_ok=True)
 w=a.work/'input.wav';write_bytes(w,wav_bytes([0]*1024,24,48000,3))
 raw=fresh(a.work/'control.dtshd');run([a.encoder,'--mode','xll','--predictor','0','--entropy','linear','-i',w,'-o',raw,'--no-progress'])
 base=raw.read_bytes();r=Reader(base);r.get(43);exss_size=r.get(8)+1
 q=Reader(base[exss_size:]);assert q.get(32)==0x41a29547;q.get(4);common=q.get(8)+1
 sub=exss_size+common;q=Reader(base[sub:]);subsize=q.get(10)+1
 report={'status':'RUNNING','purpose':'Header capability diagnostics, not lossless support validation','input_wav_sha256':sha(w),'encoder_sha256':sha(a.encoder),'ffmpeg_sha256':sha(a.ffmpeg),'dcadec_sha256':sha(a.dcadec),'cases':[]}
 for name in ('control','storage32','pcm32_storage24','176400_fullband_flag','192000_fullband_flag'):
  b=bytearray(base)
  if name=='storage32':
   patch(b,121,5,31);patch(b,sub*8+16,5,31);patch(b,sub*8+21,5,31)
  elif name=='pcm32_storage24':patch(b,sub*8+16,5,31)
  elif name.endswith('_flag'):
   idx=8 if name.startswith('176') else 14;patch(b,126,4,idx);patch(b,sub*8+26,4,idx);patch(b,sub*8+54,1,1)
  crc(b,5,exss_size);crc(b,sub,sub+subsize)
  src=a.work/(name+'.dtshd');write_bytes(src,b)
  for label,cmd in [('ffmpeg',[a.ffmpeg,'-v','warning','-xerror','-err_detect','crccheck+explode','-f','dts','-i',src,'-c:a','pcm_s32le','-f','s32le',fresh(a.work/(name+'.s32'))]),('libdcadec',[a.dcadec,'-q',src,fresh(a.work/(name+'.wav'))])]:
   result=run(cmd,False)
   control_hash=None
   if name=='control':
    assert result.returncode==0,(label,result.stderr)
    if label=='ffmpeg':decoded=(a.work/'control.s32').read_bytes()
    else:
     decoded,rate,channels=wav_pcm32(a.work/'control.wav');assert rate==48000 and channels==2
    assert decoded==bytes(512*2*4)
    control_hash=hashlib.sha256(decoded).hexdigest()
   else:
    assert result.returncode!=0,(label,name,'unexpectedly accepted; investigate')
    assert 'checksum' not in result.stderr.lower() and 'crc check' not in result.stderr.lower(),result.stderr
   if name=='storage32' and label=='ffmpeg':assert '32-bit XLL storage resolution' in result.stderr,result.stderr
   if name.endswith('_flag') and label=='ffmpeg':assert 'Extra XLL frequency bands' in result.stderr,result.stderr
   report['cases'].append({'name':name,'decoder':label,'returncode':result.returncode,'diagnostic':result.stderr,'encoded_sha256':sha(src),'control_pcm32_sha256':control_hash})
 report['status']='PASS';report['meaning']='Control decodes; requested header features reach expected decoder rejection paths. No new profile is validated.'
 write_text(a.work/'report.json',json.dumps(report,indent=2));print('PASS',len(report['cases']),'capability checks; new profiles remain unsupported')
if __name__=='__main__':main()
