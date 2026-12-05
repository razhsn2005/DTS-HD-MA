"""Create the local Windows x64 release archive from validated repository files.

Run the documented validation commands first. External decoders, research files,
PDF specifications, audio fixtures and the original dtsenc.exe are not packaged.
"""
import argparse,hashlib,json,shutil,subprocess,zipfile,datetime
from pathlib import Path


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--encoder',type=Path,default=Path('build/mingw/dtshdmaenc.exe'))
 ap.add_argument('--output',type=Path,default=Path('dist/dtshdmaenc-0.5.0-windows-x64.zip'))
 a=ap.parse_args();root=Path(__file__).resolve().parents[1]
 executable=a.encoder.resolve();version=subprocess.check_output([str(executable),'--version'],text=True).strip()
 assert version=='dtshdmaenc 0.5.0',version
 enc_hash=digest(executable)
 required=['validation-results','combined-validation-results','bitrate-validation-results','expanded-validation-results','surround-validation-results','gapless-validation-results','endurance-validation-results','gapless-endurance-results','gapless-edge-results','v0.5-benchmark-results']
 for name in required:
  report=json.loads((root/'docs'/f'{name}.json').read_text());assert report['status']=='PASS',name
  assert report['encoder_sha256']==enc_hash,(name,'not the validated executable')
 for name in ['secondary-validation-results','combined-secondary-validation-results','bitrate-secondary-validation-results','expanded-secondary-validation-results','surround-secondary-validation-results','gapless-secondary-validation-results','surround-core-secondary-results','v0.5-preservation-results','v0.5-summary']:
  assert json.loads((root/'docs'/f'{name}.json').read_text())['status']=='PASS',name
 if executable!=root/'dtshdmaenc.exe':shutil.copyfile(executable,root/'dtshdmaenc.exe')
 files={root/p for p in ('.gitignore','CMakeLists.txt','README.md','SPECSHEET.md','dtshdmaenc.exe')}
 for folder in ('src','include','tests','tools','docs'):
  for p in (root/folder).rglob('*'):
   if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.cpp','.hpp','.py','.md','.json','.log'):files.add(p)
 # Retain only source/documentation supplied with the Core project, not its
 # generated media, cached bytecode, private VCS data or executable artifacts.
 for folder in ('src','tests'):
  for p in (root/'DTSENC'/folder).rglob('*'):
   if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.cpp','.hpp','.py','.ps1','.json'):files.add(p)
 files.update((root/'DTSENC').glob('*.md'))
 for n in ('build.ps1','.gitignore'):
  p=root/'DTSENC'/n
  if p.is_file():files.add(p)
 manifest_path=root/'docs/build-manifest.json';files.discard(manifest_path)
 summary=json.loads((root/'docs/v0.5-summary.json').read_text())
 manifest={'version':'0.5.0','created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'platform':'Windows x64','compiler':'MinGW-w64 GCC 16.2.0','build':'CMake Ninja Release C++20, static C++ runtime; Core adapter -O2, no fast-math','executable_sha256':enc_hash,'runtime_dependencies':'Windows system DLLs only (KERNEL32 and Universal CRT API sets)','tests':summary['suites'],'manifest_excludes_itself':True,'files':{p.relative_to(root).as_posix():digest(p) for p in sorted(files)}}
 manifest_path.write_text(json.dumps(manifest,indent=2),encoding='utf-8');files.add(manifest_path)
 a.output.parent.mkdir(parents=True,exist_ok=True)
 with zipfile.ZipFile(a.output,'w',zipfile.ZIP_DEFLATED,compresslevel=9) as archive:
  for p in sorted(files):archive.write(p,p.relative_to(root).as_posix())
 with zipfile.ZipFile(a.output) as archive:
  assert archive.testzip() is None
  for name,expected in manifest['files'].items():assert hashlib.sha256(archive.read(name)).hexdigest()==expected,name
 checksum=digest(a.output);a.output.with_suffix('.zip.sha256').write_text(checksum+'  '+a.output.name+'\n',encoding='ascii')
 print('PASS release archive:',a.output,'files=',len(files),'bytes=',a.output.stat().st_size,'sha256=',checksum)
 print('Executable SHA-256:',enc_hash)
if __name__=='__main__':main()
