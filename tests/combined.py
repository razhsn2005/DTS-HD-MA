"""Core byte preservation + independent full-MA and Core-only decoder oracles."""
import argparse
import binascii
import json
import math
from pathlib import Path
import struct
import time
from roundtrip import Reader, generate, inspect_stream, run, sha, wav_bytes


def inspect_combined(data, rate, channels):
    pos, cores, extensions, count = 0, bytearray(), bytearray(), 0
    duration = 1024 if channels == 6 else 512
    while pos < len(data):
        assert pos % 4 == 0
        c = Reader(data[pos:])
        assert c.get(32) == 0x7ffe8001
        assert c.get(1) == 1 and c.get(5) == 31 and c.get(1) == 0
        assert (c.get(7) + 1) * 32 == duration
        size = c.get(14) + 1
        assert c.get(6) == (9 if channels == 6 else 2)
        assert c.get(4) == (8 if rate == 44100 else 13)
        assert size == (4026 if channels == 6 else 1114 if rate == 44100 else 1024)
        cores.extend(data[pos:pos+size]); pos += size
        padding = (-pos) % 4
        assert data[pos:pos+padding] == bytes(padding)
        pos += padding
        r = Reader(data[pos:])
        assert r.get(32) == 0x64582025
        assert r.get(8) == 0 and r.get(2) == 0 and r.get(1) == 0
        hs, fs = r.get(8)+1, r.get(16)+1
        assert fs <= len(data)-pos and binascii.crc_hqx(data[pos+5:pos+hs], 0xffff) == 0
        assert r.get(1) == 1 and r.get(2) == (1 if rate == 44100 else 2)
        assert (r.get(3)+1)*512 == duration
        assert r.get(1) == 0 and r.get(3) == 0 and r.get(3) == 0
        assert r.get(1) == 1 and r.get(8) == 1 and r.get(1) == 0
        assert r.get(16)+1 == fs-hs
        start = r.pos
        ds = r.get(9)+1
        assert r.get(3) == 0 and r.get(3) == 0
        assert r.get(5)+1 in (16, 24)
        assert r.get(4) == (6 if rate == 44100 else 12)
        assert r.get(8)+1 == channels and r.get(1) == 1
        if channels > 2: assert r.get(1) == 0
        assert r.get(1) == 1 and r.get(2) == 3
        assert r.get(16) == (15 if channels == 6 else 2)
        assert r.get(3) == 0 and r.get(2) == 0
        assert r.get(2) == 0 and r.get(12) == 0x201
        assert r.get(16)+1 == fs-hs and r.get(1) == 1
        assert r.get(4) == 0 and r.get(5) == 0 and r.get(1) == 0 and r.get(16) == 0
        assert r.get(3) == 0 and r.get(1) == 0
        assert r.pos <= start+ds*8
        r.pos = start+ds*8
        assert r.get(1) == 1 and r.get(2) == 0 and r.get(3) == 0
        extensions.extend(data[pos:pos+fs]); pos += fs; count += 1
    assert pos == len(data)
    assert inspect_stream(extensions, duration)[0] == count
    return bytes(cores), count


def rf64(data, samples):
    # Replace RIFF header and data length; leading ds64 has no extra size entries.
    body = bytearray(data[12:]); pos = 0
    while pos < len(body):
        size = struct.unpack_from('<I', body, pos+4)[0]
        if body[pos:pos+4] == b'data':
            struct.pack_into('<I', body, pos+4, 0xffffffff); data_size = size
        pos += 8+size+(size&1)
    total = 48+len(body)
    return b'RF64\xff\xff\xff\xffWAVEds64'+struct.pack('<IQQQI',28,total-8,data_size,samples,0)+body


def main():
    ap = argparse.ArgumentParser()
    for key in ('encoder', 'reference', 'ffmpeg', 'ffprobe'):
        ap.add_argument('--'+key, required=True, type=Path)
    ap.add_argument('--legacy', type=Path)
    ap.add_argument('--work', required=True, type=Path)
    args = ap.parse_args(); args.work.mkdir(parents=True, exist_ok=True)
    started = time.time()
    report = {'status':'RUNNING','encoder_sha256':sha(args.encoder),
              'reference_sha256':sha(args.reference),'ffmpeg_sha256':sha(args.ffmpeg),
              'ffmpeg_version':run([args.ffmpeg,'-version']).stdout,
              'legacy_sha256':sha(args.legacy) if args.legacy else None,'cases':[], 'checks':[]}
    def fresh(path):
        for attempt in range(21):
            try:
                path.unlink(missing_ok=True)
                break
            except PermissionError:
                if attempt==20: raise
                time.sleep(0.05)
        return path
    def decode(source, dest, core=False):
        flags = ['-core_only','1'] if core else []
        p = run([args.ffmpeg,'-v','error','-xerror','-err_detect','crccheck+explode',*flags,
                 '-f','dts','-i',source,'-map','0:a:0','-c:a','pcm_s32le','-f','s32le',fresh(dest)])
        assert not p.stderr.strip(), p.stderr
        return dest.read_bytes()
    def write_fixture(path, data):
        # External scanners can briefly retain a previously decoded fixture.
        # Retry only sharing/access failures; all content checks remain strict.
        for attempt in range(21):
            try:
                path.write_bytes(data)
                return
            except PermissionError:
                if attempt == 20: raise
                time.sleep(0.05)
    def check(name, rate, mask, bits, values, *, floating=False, container=False, options=(), silence=0):
        folder = args.work/name; folder.mkdir(exist_ok=True)
        channels = mask.bit_count(); n = len(values)//channels
        duration = 1024 if channels == 6 else 512
        frames = silence or (n+1024+duration-1)//duration
        delay = 0 if silence else 480
        tail = frames*duration-n-delay
        if floating:
            # Round source to float32 first, independently implement specified conversion.
            v = [struct.unpack('<f',struct.pack('<f',x))[0] for x in values]
            integer = [max(-8388608,min(8388607,math.floor(x*8388608+0.5) if x>=0 else math.ceil(x*8388608-0.5))) for x in v]
            canonical = [x*256 for x in integer]; core_bits=24
        elif bits==32:
            canonical=values; integer=[x//256 for x in values]; core_bits=24
        else:
            canonical=[x*(1<<(32-bits)) for x in values]; integer=values; core_bits=bits
        expected = struct.pack('<'+'i'*(frames*duration*channels),
                               *([0]*(delay*channels)+canonical+[0]*(tail*channels)))
        wav = folder/'input.wav'; encoded = fresh(folder/'encoded.dtshd')
        wave = wav_bytes(values,bits,rate,mask,floating=floating)
        write_fixture(wav, rf64(wave,n) if container else wave)
        input_args = ['--silence-frames',str(silence)] if silence else ['-i',wav]
        result = run([args.encoder,*input_args,'-o',encoded,'--progress-format','json','--progress-interval','1','--stats',*options])
        events = [json.loads(line) for line in result.stderr.splitlines()]
        assert events and events[-1]['final'] and events[-1]['progress']==1
        assert events[-1]['output_bytes']==encoded.stat().st_size
        assert f'delay_samples={delay}' in result.stdout and f'padding_samples={tail}' in result.stdout
        core_bytes, actual_frames = inspect_combined(encoded.read_bytes(),rate,channels)
        assert frames==actual_frames
        probe = json.loads(run([args.ffprobe,'-v','error','-f','dts','-show_streams','-of','json',encoded]).stdout)['streams'][0]
        assert probe['profile']=='DTS-HD MA' and int(probe['sample_rate'])==rate and probe['channels']==channels
        assert probe['channel_layout']==('5.1(side)' if channels==6 else 'stereo')
        actual = decode(encoded,folder/'decoded.s32')
        assert actual==expected, name+' MA PCM mismatch'
        extracted = fresh(folder/'extracted.dts')
        run([args.encoder,'--extract-core','-i',encoded,'-o',extracted,'--no-progress'])
        assert extracted.read_bytes()==core_bytes
        standalone = fresh(folder/'standalone.dts')
        run([args.encoder,'--mode','core',*input_args,'-o',standalone,'--no-progress'])
        assert standalone.read_bytes()==core_bytes
        # Original narrow-main Core CLI cannot open Unicode paths. Give that
        # unchanged oracle equivalent PCM under ASCII paths; new CLI uses Unicode.
        ref_folder = args.work if not name.isascii() else folder
        reference_wav = ref_folder/'reference.wav'
        write_fixture(reference_wav, wav_bytes(integer,core_bits,rate,mask))
        ref_args = ['--silence-frames',str(silence)] if silence else ['-i',reference_wav]
        for label, executable in [('reference',args.reference),('legacy',args.legacy)]:
            if not executable: continue
            ref = fresh(ref_folder/(label+'.dts'))
            run([executable,*ref_args,'-o',ref,'--no-progress'])
            assert ref.read_bytes()==core_bytes, name+' differs from '+label
        # FFmpeg's own Core extraction is another byte-preservation oracle.
        extracted_ff = fresh(folder/'ffmpeg-core.dts')
        run([args.ffmpeg,'-v','error','-f','dts','-i',encoded,'-map','0:a:0','-c:a','copy','-bsf:a','dca_core','-f','dts',extracted_ff])
        assert extracted_ff.read_bytes()==core_bytes
        fallback=decode(encoded,folder/'fallback.s32',True)
        core_pcm=decode(extracted,folder/'core.s32',True)
        assert fallback==core_pcm and len(fallback)==len(expected)
        report['cases'].append({'name':name,'rate':rate,'channels':channels,'bits':bits,'floating':floating,
              'input_samples':n,'delay_samples':delay,'padding_samples':tail,'frames':frames,
              'sample_values_compared':len(expected)//4,'differing_samples':0,
              'encoded_sha256':sha(encoded),'pcm32_sha256':sha(folder/'decoded.s32'),
              'core_sha256':sha(extracted),'core_matches_supplied_source':True,
              'core_matches_original_binary':bool(args.legacy),'ffmpeg_extraction_matches':True,
              'core_only_decoding_matches':True,'encoder_stdout':result.stdout})
    try:
        for rate,mask in [(44100,3),(48000,3),(48000,1551)]:
            c=mask.bit_count(); f=1024 if c==6 else 512
            for bits in (16,24):
                for pattern in ('silence','impulses','extremes','random','correlated','ramp'):
                    check(f'{rate}-{c}-{bits}-{pattern}',rate,mask,bits,generate(pattern,bits,c,2*f+1))
            for n in (1,479,480,511,512,1025):
                check(f'{rate}-{c}-boundary-{n}',rate,mask,16,generate('impulses',16,c,n))
            check(f'{rate}-{c}-pcm32',rate,mask,32,[x*256 for x in generate('random',24,c,f+1)])
            floats = [-1,1,0,-0.0,0.5,-0.5,2**-24,-2**-24,0.12345,-0.9999]
            check(f'{rate}-{c}-float',rate,mask,32,[floats[i%len(floats)] for i in range((f+1)*c)],floating=True)
            check(f'{rate}-{c}-RF64',rate,mask,24,generate('random',24,c,f+1),container=True)
        for order in range(4):
            for entropy in ('linear','rice'):
                check(f'fixed-{order}-{entropy}',48000,3,24,generate('ramp',24,2,1027),options=('--predictor',str(order),'--entropy',entropy))
        check('silence-generator',48000,3,16,[0]*2048,silence=2)
        check('Unicode-音声-آواز',48000,3,16,generate('impulses',16,2,513))
        check('surround-continuous',48000,1551,24,generate('random',24,6,100*1024+17))
        # Rejection paths with valid WAVs, malformed RF64, and option conflicts.
        for name, rate, mask, bits, vals, extra in [
            ('ma-low-rate',16000,4,16,[0]*512,()),
            ('ma-7.1-96k',96000,1599,16,[0]*4096,()),
            ('ma-96k',96000,3,16,[0]*2048,()),
            ('ma-6.1-96k',96000,1807,16,[0]*7168,()),
            ('ma-5.1(side)-24k',24000,1551,16,[0]*6144,()),
            ('ma-full32',48000,3,32,[0]*2048+[1,0],()),
            ('ma-float-nan',48000,3,32,[float('nan'),0],('float',)),
            ('core-xll-option',48000,3,16,[0]*1024,('--mode','core','--entropy','rice')),
            ('ma-bad-mode',48000,3,16,[0]*1024,('--mode','bogus')),
        ]:
            folder=args.work/name;folder.mkdir(exist_ok=True)
            w=folder/'input.wav';o=fresh(folder/'rejected.dtshd')
            floating=extra==('float',)
            w.write_bytes(wav_bytes(vals,bits,rate,mask,floating=floating))
            p=run([args.encoder,'-i',w,'-o',o,*(() if floating else extra)],False)
            assert p.returncode and not o.exists() and not list(folder.glob('*.dtsenc-work'))
            report['checks'].append({'name':name,'status':'PASS','diagnostic':p.stderr.strip()})
        folder=args.work/'48000-2-24-random'
        corrupt=bytearray((folder/'encoded.dtshd').read_bytes());corrupt[1024+8]^=1
        bad=folder/'bad-crc.dtshd';bad.write_bytes(corrupt);out=fresh(folder/'bad-core.dts')
        p=run([args.encoder,'--extract-core','-i',bad,'-o',out],False)
        assert p.returncode and not out.exists() and not list(folder.glob('*.dtsenc-work')), (p.returncode,p.stderr,list(folder.glob('*.dtsenc-work')))
        report['checks'].append({'name':'corrupt-EXSS-extraction-rejected','status':'PASS','diagnostic':p.stderr.strip()})
        # Existing destination must remain untouched on both encoding and extraction.
        for extra in ([],['--extract-core']):
            src=folder/('encoded.dtshd' if extra else 'input.wav');dest=folder/'extracted.dts';before=dest.read_bytes()
            p=run([args.encoder,*extra,'-i',src,'-o',dest],False)
            assert p.returncode and dest.read_bytes()==before
        report['checks'].append({'name':'no-clobber-both-operations','status':'PASS'})
        # Preserve the legacy extractor's raw Core and little-endian packing paths.
        source=folder/'extracted.dts'; raw=source.read_bytes()
        little=bytearray(raw)
        little[0::2],little[1::2]=raw[1::2],raw[0::2]
        for label, data in [('raw',raw),('little-endian',little)]:
            src=folder/(label+'.dts');dst=fresh(folder/(label+'-copy.dts'));src.write_bytes(data)
            run([args.encoder,'--extract-core','-i',src,'-o',dst,'--no-progress'])
            assert dst.read_bytes()==data
            report['checks'].append({'name':'extract-'+label,'status':'PASS'})
        w=folder/'input.wav'; base=rf64(w.read_bytes(),1025)
        # This source has 1025 frames/channel; exercise ds64 overflow and consistency.
        for label, offset, value in [('rf64-length',20,0),('rf64-data-overflow',28,2**64-1),('rf64-count',36,1)]:
            b=bytearray(base);struct.pack_into('<Q',b,offset,value)
            src=folder/(label+'.wav');dst=fresh(folder/(label+'.dtshd'));src.write_bytes(b)
            p=run([args.encoder,'-i',src,'-o',dst],False)
            assert p.returncode and not dst.exists()
            report['checks'].append({'name':label,'status':'PASS','diagnostic':p.stderr.strip()})
        # RF64 and RIFF are equivalent for lossless-only mode too.
        samples=generate('random',24,2,1024)
        outputs=[]
        for label, data in [('riff',wav_bytes(samples,24,48000,3)),('rf64',rf64(wav_bytes(samples,24,48000,3),1024))]:
            src=folder/(label+'-xll.wav');dst=fresh(folder/(label+'-xll.dtshd'));src.write_bytes(data)
            run([args.encoder,'--mode','xll','-i',src,'-o',dst]);outputs.append(dst.read_bytes())
        assert outputs[0]==outputs[1]
        report['checks'].append({'name':'rf64-xll-equivalence','status':'PASS'})
        report['status']='PASS'
    except Exception as exc:
        report['status']='FAIL';report['error']=str(exc);raise
    finally:
        report['elapsed_seconds']=time.time()-started
        report['sample_values_compared']=sum(c['sample_values_compared'] for c in report['cases'])
        (args.work/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(f"PASS: {len(report['cases'])} combined lossless/Core cases; {report['sample_values_compared']} exact samples; {len(report['checks'])} edge checks")


if __name__=='__main__': main()
