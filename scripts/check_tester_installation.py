"""Check a private tester wheel in a fresh source-free base environment."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import venv
import zipfile


def check(wheel, output):
    wheel=Path(wheel).resolve()
    with zipfile.ZipFile(wheel) as archive:
        names=archive.namelist()
        assert 'acquisition/_assets/frontend/tester.html' in names
        assert 'acquisition/_assets/source_manifest.json' in names
        assert not any(name.startswith(('tests/','scripts/','config/')) or '/.env' in name for name in names)
        manifest=json.loads(archive.read('acquisition/_assets/source_manifest.json'))
    with tempfile.TemporaryDirectory(prefix='acquisition-install-check-') as folder:
        root=Path(folder);environment=root/'venv';venv.create(environment,with_pip=True)
        python=environment/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
        subprocess.run([str(python),'-m','pip','install','--no-deps',str(wheel)],check=True,stdout=subprocess.PIPE)
        subprocess.run([str(python),'-I','-c',"""
import importlib.util,sys
from pathlib import Path
from acquisition import bootstrap
root=Path(bootstrap.__file__).parent
assert bootstrap.configuration_root()==root/'_assets/config'
assert (root/'_assets/frontend/tester.html').is_file()
for name in ('gateplane_client','gateplane_browser','sqlalchemy','apps','packages'):
    assert importlib.util.find_spec(name) is None,name
"""],cwd=root,check=True)
        result=subprocess.run([str(python),'-I','-m','acquisition.entrypoints.tester_browser','--help'],cwd=root,check=True,capture_output=True,text=True)
        assert '--config' in result.stdout
    Path(output).write_text(json.dumps({'profile':'acquisition-tester-installation.v1','source_commit':manifest['source_commit'],
        'wheel_sha256':hashlib.sha256(wheel.read_bytes()).hexdigest(),
        'checks':{'source_free_native_imports':True,'package_owned_assets':True,'optional_browser_dependencies_absent':True,'explicit_launcher':True},
        'excluded':['BFF authority','real issuer','native product effects','hosted activation']},indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wheel',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();check(args.wheel,args.output)
    print('Installed tester artifact checks passed')
