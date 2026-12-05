"""Native Matroska: real FFmpeg decoding, no atrim/filter/-t or PCM slicing.

The EBML parser checks metadata independently. The second raw decode checks the
coded timeline, and is explicitly NOT counted as proof of gapless playback.
"""
import argparse,hashlib,json,math,struct,time
from pathlib import Path
from file_io import fresh,write_bytes,write_text
from roundtrip import run,sha,generate,wav_bytes,LAYOUTS,RATES,frame_samples,DECODED_LAYOUTS


def elements(data):
    pos=0
    while pos<len(data):
        start=pos;lead=data[pos];width=1
        while not lead & (1<<(8-width)):width+=1;assert width<=4
        ident=int.from_bytes(data[pos:pos+width],'big');pos+=width;lead=data[pos];width=1
        while not lead & (1<<(8-width)):width+=1;assert width<=8
        size=int.from_bytes(data[pos:pos+width],'big')&((1<<(7*width))-1);pos+=width
        assert size<(1<<(7*width))-1 and pos+size<=len(data)
        yield ident,data[pos:pos+size];pos+=size
    assert pos==len(data)


def inspect_mka(data,n,rate,ch,bits,mode,f,delay):
    ns=lambda count:(count*1000000000+rate//2)//rate
    top=dict(elements(data));header=dict(elements(top[0x1a45dfa3]));assert header[0x4282]==b'matroska'
    assert int.from_bytes(header[0x4287],'big')==4 and int.from_bytes(header[0x4285],'big')==2
    parts=list(elements(top[0x18538067]));info=dict(elements(parts[0][1]));assert parts[0][0]==0x1549a966
    assert int.from_bytes(info[0x2ad7b1],'big')==1 and abs(struct.unpack('>d',info[0x4489])[0]-n*1e9/rate)<.1
    track=dict(elements(dict(elements(parts[1][1]))[0xae]));assert parts[1][0]==0x1654ae6b
    assert track[0x86]==(b'A_DTS' if mode=='ma' else b'A_DTS/LOSSLESS')
    assert int.from_bytes(track[0x56aa],'big')==ns(delay)
    assert int.from_bytes(track[0x56bb],'big')==ns(2*f if mode=='ma' else 0)
    audio=dict(elements(track[0xe1]));assert struct.unpack('>d',audio[0xb5])[0]==rate
    assert int.from_bytes(audio[0x9f],'big')==ch and int.from_bytes(audio[0x6264],'big')==bits
    raw=bytearray()
    for i,(ident,payload) in enumerate(parts[2:]):
        assert ident==0x1f43b675;cluster=dict(elements(payload));assert int.from_bytes(cluster[0xe7],'big')==ns(i*f)
        group=dict(elements(cluster[0xa0]));assert group[0xa1][:4]==b'\x81\0\0\0';raw.extend(group[0xa1][4:])
        assert int.from_bytes(group[0x9b],'big')==ns((i+1)*f)-ns(i*f)
        assert int.from_bytes(group.get(0x75a2,b'\0'),'big',signed=True)==ns(max(0,min(f,(i+1)*f-delay-n)))
    return bytes(raw),len(parts)-2


def main():
    ap=argparse.ArgumentParser()
    for key in ('encoder','ffmpeg','ffprobe','work'):ap.add_argument('--'+key,type=Path,required=True)
    a=ap.parse_args();a.work.mkdir(parents=True,exist_ok=True)
    report={'status':'RUNNING','encoder_sha256':sha(a.encoder),'ffmpeg_sha256':sha(a.ffmpeg),'automatic_decoder_trim':True,'manual_trim':False,'cases':[],'checks':[]}
    def decode(src,dest,raw=False,core=False):
        p=run([a.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode',*(['-core_only','1'] if core else []),*(['-f','dts'] if raw else []),'-i',src,'-c:a','pcm_s32le','-f','s32le',fresh(dest)])
        assert not p.stderr.strip(),p.stderr
        return dest.read_bytes()
    def check(name,mask,rate,bits,mode,n,bitrate='half',pattern='random'):
        ch=mask.bit_count();f=(1024 if ch>2 else 512) if mode=='ma' else frame_samples(rate);delay=f if mode=='ma' else 0;prefix=f-480 if mode=='ma' else 0
        t=((n+prefix+(1024 if mode=='ma' else 0)+f-1)//f)*f
        pcm=generate(pattern,bits,ch,n)
        # Nonzero distinct boundary samples reveal an off-by-one or hidden silence.
        if pattern!='silence':
            for c in range(ch):pcm[c]=(1<<(bits-2))+c;pcm[(n-1)*ch+c]=-(1<<(bits-2))+c
        d=a.work/name;d.mkdir(exist_ok=True);w=d/'input.wav';write_bytes(w,wav_bytes(pcm,bits,rate,mask));o=fresh(d/'encoded.mka')
        opts=['--mode',mode]+(['--bitrate',bitrate] if mode=='ma' else [])
        start=time.perf_counter();log=run([a.encoder,*opts,'--gapless','-i',w,'-o',o,'--no-progress']).stdout;enc_time=time.perf_counter()-start
        assert f'delay_samples={delay} padding_samples={t-n-delay}' in log and 'playback=metadata-trimmed' in log
        source=struct.pack('<'+'i'*len(pcm),*[x*(1<<(32-bits)) for x in pcm])
        start=time.perf_counter();actual=decode(o,d/'decoded.s32');dec_time=time.perf_counter()-start
        assert len(actual)==n*ch*4 and actual==source,(name,len(actual),len(source))
        assert actual[:ch*4]==source[:ch*4] and actual[-ch*4:]==source[-ch*4:]
        meta=json.loads(run([a.ffprobe,'-v','error','-i',o,'-show_streams','-show_format','-of','json']).stdout)
        st=meta['streams'][0];assert st['codec_name']=='dts' and st['profile']=='DTS-HD MA' and st['channel_layout']==DECODED_LAYOUTS[mask] and int(st['sample_rate'])==rate
        assert abs(float(meta['format']['duration'])-n/rate)<.0000011,(name,meta['format'])
        raw,frames=inspect_mka(o.read_bytes(),n,rate,ch,bits,mode,f,delay);assert frames*f==t
        elementary=d/'encoded.dtshd';write_bytes(elementary,raw)
        coded=decode(elementary,d/'coded.s32',True);assert coded==bytes(delay*ch*4)+source+bytes((t-delay-n)*ch*4)
        # Stream-copy demux must retain every access unit, including discard-only
        # flush packets; trimming affects presentation, never codec payload bytes.
        demux=fresh(d/'demux.dtshd');run([a.ffmpeg,'-v','error','-i',o,'-c:a','copy','-f','dts',demux]);assert demux.read_bytes()==raw
        if mode=='ma':
            cp=decode(o,d/'fallback.s32',core=True);cc=min(6,ch);assert len(cp)==n*cc*4
            # Core is lossy; exact comparison is against its raw decoded timeline,
            # not the original source. Only this fallback oracle slices PCM.
            cr=decode(elementary,d/'fallback-raw.s32',True,True)
            assert cp==cr[delay*cc*4:(delay+n)*cc*4]
        report['cases'].append({'name':name,'mode':mode,'rate':rate,'channels':ch,'bits':bits,'bitrate':bitrate if mode=='ma' else None,'input_samples':n,'decoded_samples':n,'coded_samples':t,'delay_samples':delay,'padding_samples':t-delay-n,'sample_values_compared':n*ch,'differing_samples':0,'source_pcm32_sha256':hashlib.sha256(source).hexdigest(),'pcm32_sha256':sha(d/'decoded.s32'),'encoded_sha256':sha(o),'raw_sha256':sha(elementary),'automatic_trim':True,'encode_seconds':enc_time,'decode_seconds':dec_time})
        write_text(a.work/'report.json',json.dumps(report,indent=2))
    try:
        for layout,mask in LAYOUTS.items():
            for bits in (16,24):
                for rate in RATES:check(f'xll-{layout}-{rate}-{bits}',mask,rate,bits,'xll',frame_samples(rate)+1)
                for rate in (32000,44100,48000):
                    for bitrate in ('half','full'):check(f'ma-{layout}-{rate}-{bits}-{bitrate}',mask,rate,bits,'ma',(1024 if mask.bit_count()>2 else 512)+1,bitrate)
        for mask in (4,3,1551,1807,1599):
            for rate in (32000,44100,48000):
                for bits in (16,24):
                    for mode in ('ma','xll'):
                        f=(1024 if mask.bit_count()>2 else 512) if mode=='ma' else frame_samples(rate)
                        for n in (1,31,479,f-1,f,f+1,2*f-1,2*f,2*f+1):check(f'boundary-{mask}-{rate}-{bits}-{mode}-{n}',mask,rate,bits,mode,n)
        for mode in ('ma','xll'):
            for mask in (1807,1599):
                for pattern in ('silence','impulses','ramp','extremes','correlated'):check(f'pattern-{mode}-{mask}-{pattern}',mask,48000,24,mode,4097,'full',pattern)
        w=a.work/report['cases'][0]['name']/'input.wav'
        for label,extra,dest in [('core',['--mode','core'],'bad.mka'),('raw',[],'bad.dtshd'),('silence',['--silence-frames','1'],'bad.mka'),('extract',['--extract-core'],'bad.mka')]:
            o=fresh(a.work/dest);r=run([a.encoder,'--gapless',*extra,*([] if label=='silence' else ['-i',w]),'-o',o],False)
            assert r.returncode and not o.exists() and not Path(str(o)+'.dtsenc-work').exists();report['checks'].append({'name':label,'status':'PASS'})
        # No-clobber also applies to the new container output.
        c=a.work/report['cases'][0]['name'];before=sha(c/'encoded.mka');r=run([a.encoder,'--mode','xll','--gapless','-i',c/'input.wav','-o',c/'encoded.mka'],False);assert r.returncode and sha(c/'encoded.mka')==before
        report['checks'].append({'name':'no-clobber','status':'PASS'});report['status']='PASS'
    except Exception as e:report['status']='FAIL';report['error']=str(e);raise
    finally:write_text(a.work/'report.json',json.dumps(report,indent=2))
    print('PASS:',len(report['cases']),'automatically trimmed Matroska cases')
if __name__=='__main__':main()
