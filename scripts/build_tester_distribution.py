"""Build the private tester wheel and static assets from one committed source.

Only reviewed src/config/frontend inputs enter the stage. Runtime secrets,
workspace databases, reports and environment files never enter this artifact.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def build(output, commit='HEAD'):
    output = Path(output).resolve()
    if output.exists(): raise ValueError('Choose a new artifact directory')
    def git(*args):
        return subprocess.check_output(['git',*args],cwd=ROOT)
    revision = git('rev-parse','--verify','--end-of-options',commit+'^{commit}').decode().strip()
    if git('show',revision+':scripts/build_tester_distribution.py') != Path(__file__).read_bytes():
        raise ValueError('Run the builder from the requested committed source')
    build_environment={**os.environ,'SOURCE_DATE_EPOCH':git('show','-s','--format=%ct',revision).decode().strip()}
    names = git('ls-tree','-rz',revision,'--','src','config','frontend','pyproject.toml').split(b'\0')
    inputs = {}
    with tempfile.TemporaryDirectory(prefix='acquisition-private-build-') as folder:
        stage = Path(folder)
        for item in filter(None,names):
            metadata, path = item.split(b'\t',1)
            mode, kind, blob = metadata.decode().split()
            name = path.decode()
            if mode not in {'100644','100755'} or kind != 'blob' or any(p.startswith('.') for p in Path(name).parts):
                raise ValueError('Only regular reviewed source files may enter the artifact')
            raw = git('cat-file','blob',blob)
            inputs[name] = hashlib.sha256(raw).hexdigest()
            target = stage / name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(raw)
        subprocess.run(['pnpm','--dir',str(stage/'frontend'),'install','--frozen-lockfile'],check=True,stdout=subprocess.PIPE)
        subprocess.run(['pnpm','--dir',str(stage/'frontend'),'run','build'],check=True,stdout=subprocess.PIPE)
        assets = stage / 'src/acquisition/_assets'
        shutil.copytree(stage/'config', assets/'config')
        shutil.copytree(stage/'frontend/dist', assets/'frontend')
        manifest = {'profile':'acquisition-tester-artifact.v1','source_commit':revision,'inputs':inputs}
        (assets/'source_manifest.json').write_text(json.dumps(manifest,sort_keys=True)+'\n')
        # Drop build-only frontend inputs; package discovery admits acquisition only.
        output.mkdir(parents=True)
        subprocess.run([sys.executable,'-m','pip','wheel','--no-deps','--wheel-dir',str(output),str(stage)],check=True,env=build_environment,stdout=subprocess.PIPE)
    manifest['wheels'] = {p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in output.glob('*.whl')}
    (output/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    return manifest


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--commit',default='HEAD')
    args=parser.parse_args()
    result=build(args.output,args.commit)
    print(json.dumps({'source_commit':result['source_commit'],'wheels':result['wheels']}))
