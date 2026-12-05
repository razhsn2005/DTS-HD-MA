"""6.1/7.1 original-audio XLL with independently checked 5.1 Core authoring mix."""
import argparse,hashlib,json,math,struct,time
from pathlib import Path
from file_io import fresh,write_bytes,write_text
from roundtrip import run,sha,generate,wav_bytes,Reader,inspect_stream,DECODED_LAYOUTS


def downmix(pcm,ch):
    def rounded(v):return (1 if v>=0 else -1)*((abs(v)+32768)//65536)
    out=[]
    for i in range(0,len(pcm),ch):
        s=pcm[i:i+ch];side=5 if ch==7 else 6
        out.extend(rounded(x*32768) for x in s[:4])
        out.extend((rounded(s[side]*32768+s[4]*23170),rounded(s[side+1]*32768+s[4 if ch==7 else 5]*23170)))
    return out


def split_stream(data,rate,bitrate):
    pos=0;core=bytearray();ext=bytearray();frames=0
    size=1509750*1024//(8*rate) if bitrate=='full' else 768000*1024//(16*rate)*2
    while pos<len(data):
        r=Reader(data[pos:]);assert r.get(32)==0x7ffe8001;r.get(7)
        assert (r.get(7)+1)*32==1024 and r.get(14)+1==size
        assert r.get(6)==9 and r.get(4)=={32000:3,44100:8,48000:13}[rate] and r.get(5)==(24 if bitrate=='full' else 15)
        core.extend(data[pos:pos+size]);pos+=size
        while pos%4:assert data[pos]==0;pos+=1
        r=Reader(data[pos:]);assert r.get(32)==0x64582025;r.get(11);r.get(8);n=r.get(16)+1
        ext.extend(data[pos:pos+n]);pos+=n;frames+=1
    assert pos==len(data);assert inspect_stream(ext,1024)[0]==frames
    return bytes(core),frames,size


def main():
    ap=argparse.ArgumentParser()
    for key in ('encoder','ffmpeg','ffprobe','work'):ap.add_argument('--'+key,type=Path,required=True)
    a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
    report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'ffmpeg_sha256':sha(a.ffmpeg),'cases':[]}
    def decode(src,dest,core=False):
        p=run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode',*(['-core_only','1'] if core else []),'-f','dts','-i',src,'-c:a','pcm_s32le','-f','s32le',fresh(dest)])
        assert not p.stderr.strip(),p.stderr
        return dest.read_bytes()
    def check(name,mask,rate,bits,bitrate,pcm,active=None):
        ch=mask.bit_count();n=len(pcm)//ch;t=((n+1024+1023)//1024)*1024
        d=a.work/name;d.mkdir(exist_ok=True);w=d/'input.wav';write_bytes(w,wav_bytes(pcm,bits,rate,mask));o=fresh(d/'encoded.dtshd')
        begin=time.perf_counter();log=run([a.encoder,'-i',w,'-o',o,'--bitrate',bitrate,'--layout',DECODED_LAYOUTS[mask],'--no-progress']).stdout;elapsed=time.perf_counter()-begin
        assert f'delay_samples=480 padding_samples={t-n-480}' in log
        source=struct.pack('<'+'i'*len(pcm),*[x*(1<<(32-bits)) for x in pcm])
        expected=bytes(480*ch*4)+source+bytes((t-n-480)*ch*4)
        actual=decode(o,d/'decoded.s32');assert actual==expected,name
        meta=json.loads(run([a.ffprobe,'-v','error','-f','dts','-i',o,'-show_streams','-of','json']).stdout)['streams'][0]
        assert meta['channel_layout']==DECODED_LAYOUTS[mask] and meta['profile']=='DTS-HD MA' and int(meta['sample_rate'])==rate
        core,frames,size=split_stream(o.read_bytes(),rate,bitrate);assert frames*1024==t
        extracted=fresh(d/'core.dts');run([a.encoder,'--extract-core','-i',o,'-o',extracted,'--no-progress']);assert extracted.read_bytes()==core
        ff=fresh(d/'ffmpeg.dts');run([a.ffmpeg,'-v','error','-f','dts','-i',o,'-c:a','copy','-bsf:a','dca_core','-f','dts',ff]);assert ff.read_bytes()==core
        # Oracle mixes the source independently in integer arithmetic. The old
        # six-channel encoding path then must produce identical Core bytes.
        reference=d/'downmix.wav';write_bytes(reference,wav_bytes(downmix(pcm,ch),bits,rate,1551))
        ref=fresh(d/'reference-core.dts');run([a.encoder,'--mode','core','--bitrate',bitrate,'-i',reference,'-o',ref,'--no-progress']);assert ref.read_bytes()==core
        standalone=fresh(d/'standalone.dts');run([a.encoder,'--mode','core','--bitrate',bitrate,'-i',w,'-o',standalone,'--no-progress']);assert standalone.read_bytes()==core
        cp=decode(extracted,d/'core.s32');assert len(cp)==t*6*4 and decode(o,d/'fallback.s32',True)==cp
        cm=json.loads(run([a.ffprobe,'-v','error','-f','dts','-i',extracted,'-show_streams','-of','json']).stdout)['streams'][0]
        assert cm['channels']==6 and cm['channel_layout']=='5.1(side)' and int(cm['sample_rate'])==rate
        if active is not None:
            destinations=({4,5} if ch==7 else {4}) if active==4 else ({5} if ch==8 and active==5 else {active if active<4 else active-(1 if ch==7 else 2)})
            values=[x[0] for x in struct.iter_unpack('<i',cp)]
            for c in range(6):assert (sum(abs(x) for x in values[c::6])>0)==(c in destinations),(name,c,destinations)
        report['cases'].append({'name':name,'rate':rate,'channels':ch,'bits':bits,'mode':'ma','bitrate':bitrate,'input_samples':n,'decoded_samples':t,'delay_samples':480,'padding_samples':t-n-480,'sample_values_compared':t*ch,'differing_samples':0,'source_pcm32_sha256':hashlib.sha256(source).hexdigest(),'trimmed_pcm32_sha256':hashlib.sha256(actual[480*ch*4:(480+n)*ch*4]).hexdigest(),'pcm32_sha256':sha(d/'decoded.s32'),'encoded_sha256':sha(o),'core_sha256':sha(extracted),'core_frame_bytes':size,'core_actual_bps':size*8*rate/1024,'downmix_core_matches':True,'encode_seconds':elapsed})
        write_text(a.work/'report.json',json.dumps(report,indent=2))
    try:
        for mask in (1807,1599):
            ch=mask.bit_count()
            for rate in (32000,44100,48000):
                for bits in (16,24):
                    for bitrate in ('half','full'):
                        for pattern in ('silence','impulses','random','ramp','extremes','correlated','distinct'):
                            pcm=generate(pattern,bits,ch,2049) if pattern!='distinct' else [round(((1<<(bits-1))-1)*.7*math.sin(2*math.pi*(c+1)*137*i/rate)) for i in range(2049) for c in range(ch)]
                            check(f'{ch}-{rate}-{bits}-{bitrate}-{pattern}',mask,rate,bits,bitrate,pcm)
                        for n in (1,479,480,1023,1024,1025):
                            check(f'{ch}-{rate}-{bits}-{bitrate}-boundary-{n}',mask,rate,bits,bitrate,generate('random',bits,ch,n))
            for bitrate in ('half','full'):
                for c in range(ch):
                    pcm=[round(1000000*math.sin(2*math.pi*137*i/48000)) if j==c else 0 for i in range(4097) for j in range(ch)]
                    check(f'{ch}-isolated-{c}-{bitrate}',mask,48000,24,bitrate,pcm,c)
        report['status']='PASS'
    except Exception as e:report['status']='FAIL';report['error']=str(e);raise
    finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
    print('PASS:',len(report['cases']),'6.1/7.1 MA, downmix, Core extraction/fallback cases')
if __name__=='__main__':main()
