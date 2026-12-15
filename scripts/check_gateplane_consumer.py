"""Opt-in conformance against pinned, unmodified Gateplane and disposable SQL.

Run with Gateplane's access-test Python environment and --gateplane-root pointing
to the reviewed commit. No deployed credentials or services are used. The default
mode uses a signed synthetic issuer/introspection fixture. Explicit --browser
mode composes Chromium and a disposable real HTTPS issuer with the BFF and native
intake. Neither mode activates hosted identity or executes live product work.
"""
import argparse
import asyncio
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import hashlib
import os
import re
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT / 'src'))
from acquisition.adapters.installed_browser import GATEPLANE_COMMIT


def source_identity(root, expected_commit):
    """Freeze a clean checkout at an independently selected immutable revision."""
    if type(expected_commit) is not str or not re.fullmatch(r'[0-9a-f]{40}', expected_commit):
        raise ValueError('Select an exact source commit, not a moving branch or tag')
    try:
        def git(*args):
            return subprocess.check_output(['git',*args],cwd=root,text=True,stderr=subprocess.PIPE).strip()
        actual=git('rev-parse','HEAD')
        dirty=git('status','--porcelain')
        tree=git('rev-parse','HEAD^{tree}')
    except (OSError,subprocess.CalledProcessError):
        raise ValueError('Use an available committed source checkout') from None
    if actual != expected_commit or dirty:
        raise ValueError('Source must be clean at the exact selected commit')
    return {'source_commit':actual,'source_tree':tree}


async def prove(gateplane, output, temp):
    # Imports from a second product exist only in this explicit operator check.
    # The installed acquisition package has no Gateplane source dependency.
    sys.path[:0] = [str(gateplane), str(ROOT / 'src')]
    from fastapi import FastAPI
    import httpx
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import NullPool
    from contracts.issuer_reference.principal_fixture import principal_database, seed_principal, seed_workspace_authority
    from tests.unit.adapters.auth.test_upstream_credentials import authority, ISSUER
    from apps.core_api.product_context import register_workspace_context
    from apps.core_api.read_decisions import register_human_decisions
    from packages.core_adapters.repositories.upstream_principal_repository import UpstreamPrincipalRepository
    from packages.core_adapters.repositories.native_attester_repository import NativeAttesterRepository
    from packages.core_domains.entities.product_principal import ControlBindingSpec
    from packages.core_domains.entities.resource_attestation import NativeAttesterSpec
    from packages.core_domains.entities.read_decision import HumanReadPolicy, ReadRule
    from packages.core_domains.entities.write_decision import HumanWritePolicy, WriteRule
    from acquisition.adapters.gateplane import TesterBinding
    from acquisition.bootstrap import build_database, build_tester_access, provision_tester_access

    with principal_database() as url:
        ids = seed_principal(url, ISSUER, 'person-1')
        seed_workspace_authority(url, ids)
        engine = create_async_engine(url.set(drivername='postgresql+asyncpg'), poolclass=NullPool)
        sessions = async_sessionmaker(engine, expire_on_commit=False)
        verifier, issue, _, _, _ = authority.__wrapped__()
        verifier.now, verifier.monotonic = time.time, time.monotonic
        capabilities = ['acquisition:intake.read.v1', 'acquisition:intake.write.v1',
                        'acquisition:outcomes.read.v1', 'acquisition:outcomes.write.v1']
        async with sessions.begin() as db:
            control = await UpstreamPrincipalRepository(db).bind(ControlBindingSpec(
                ids.tenant_b, ids.install_b, 'acquisition', ISSUER, 'service-1',
                'acquisition-control', 'control-r1', 'human-r1', 'fixture:gtm-consumer'), ids.human)
            await NativeAttesterRepository(db).bind(NativeAttesterSpec(
                control.id, 'gtm-tester', 'gtm-native-db', 'acquisition', 'fixture:gtm-consumer'), ids.human)
            for table in ('registered_applications', 'application_installations', 'application_memberships'):
                await db.execute(text(f'UPDATE {table} SET capabilities=CAST(:caps AS jsonb)'), {'caps':json.dumps(capabilities)})
            await db.execute(text('UPDATE application_memberships SET direct_capabilities=CAST(:caps AS jsonb)'), {'caps':json.dumps(capabilities)})

        @asynccontextmanager
        async def session_scope():
            async with sessions() as db:yield db

        app = FastAPI()
        register_workspace_context(app, verifier, session_scope=session_scope)
        register_human_decisions(app, verifier, session_scope=session_scope,
            read_policy=HumanReadPolicy(tuple(ReadRule('acquisition',cap,'acquisition','workspace',
                'acquisition-tester-input.v1','acquisition-workspace-subject.v1') for cap in capabilities)),
            write_policy=HumanWritePolicy(tuple(WriteRule('acquisition',cap,'acquisition','workspace',
                'acquisition-tester-input.v1','acquisition-workspace-subject.v1',False) for cap in capabilities[1::2])))
        loop = asyncio.get_running_loop()
        async def dispatch(path, headers, body):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='https://gateplane.test') as client:
                return await client.post(path, headers=headers, content=body)

        class Bridge(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_POST(self):
                response=asyncio.run_coroutine_threadsafe(dispatch(self.path, dict(self.headers),
                    self.rfile.read(int(self.headers['Content-Length']))),loop).result(10)
                self.send_response(response.status_code)
                self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(response.content)))
                self.end_headers();self.wfile.write(response.content)

        server=HTTPServer(('127.0.0.1',0),Bridge)
        thread=threading.Thread(target=server.serve_forever);thread.start()
        try:
            path=temp/'product.sqlite'
            database=build_database(path)
            with database.connect() as db:store=db.execute('SELECT id FROM application_store_identity').fetchone()[0]
            binding=TesterBinding('acquisition',str(ids.tenant_b),str(ids.install_b),str(ids.workspace_b),
                'conformance-org',store,ISSUER,'gtm-tester','gtm-native-db')
            provision_tester_access(path,binding)
            consumer=build_tester_access(path,binding,endpoint='http://127.0.0.1:'+str(server.server_port),
                control_credential=lambda:issue('control'),origin='https://tester.example.test',environment='test')
            token=issue('human',{'roles':['platform_admin'],'tenant_id':str(ids.tenant_a)})
            async with verifier:
                payload={'payload':{'request_id':'original','id':None,'expected_revision':0,'draft':{'company_name':'Authored fixture'}}}
                async def command(operation, arguments):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=consumer),base_url='https://tester.example.test') as client:
                        headers={'Origin':'https://tester.example.test','Authorization':'Bearer '+token}
                        context=await client.post('/api/tester/context',json={'operation':operation},headers=headers)
                        if context.status_code!=200:return context.status_code,context.json()
                        response=await client.post('/api/tester/commands',json={'operation':operation,'arguments':arguments,
                            'expected_scope':context.json()['scope_id']},headers=headers)
                        return response.status_code, response.json()
                status,saved=await command('companies.save',payload)
                assert status==200, ('native save status',status)
                status,retry=await command('companies.save',payload)
                assert status==200, ('native replay status',status)
                assert retry['replayed'] and retry['snapshot']==saved['snapshot']
                async with sessions.begin() as db:
                    await db.execute(text("UPDATE tenant_memberships SET status='revoked' WHERE tenant_id=:id"),{'id':ids.tenant_b})
                status,_=await command('companies.list',{'after_id':'','limit':50})
                assert status==403,'Revoked membership read product data'
                async with sessions.begin() as db:
                    count=(await db.execute(text('SELECT count(*) FROM access_write_decisions'))).scalar_one()
                    assert count>=3
                with database.connect() as db:
                    assert db.execute('SELECT count(*) FROM intake_requests').fetchone()[0]==1
                    assert db.execute('SELECT count(*) FROM intake_company_revisions').fetchone()[0]==1
                    assert db.execute('SELECT count(*) FROM model_calls').fetchone()[0]==0
            result={'gateplane_commit':GATEPLANE_COMMIT,'product_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
                'product_source_sha256':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted((ROOT/'src').rglob('*.py'))},
                'checks':{'real_gateplane_context_and_write_decisions':True,'real_http_wire':True,
                    'product_asgi_request_guard':True,
                    'migrated_disposable_postgresql':True,'native_sqlite_one_original_receipt':True,
                    'sql_membership_revocation_blocks_read':True,'platform_admin_claim_does_not_select_primary_tenant':True},
                'issuer':'synthetic signed RSA/JWKS/introspection fixture; not live OIDC',
                'excluded':['hosted activation','live model','sending','BFF login','managed Turso','full Gateplane acceptance']}
            output.write_text(json.dumps(result,indent=2)+'\n')
        finally:
            await asyncio.to_thread(server.shutdown)
            server.server_close();thread.join()
            await engine.dispose()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--gateplane-root',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True,help='New evidence path; an existing report is never overwritten')
    parser.add_argument('--gateplane-runtime-commit',default=GATEPLANE_COMMIT,help='Exact authority-service revision under test; defaults to the reviewed package pin and never changes installed package requirements')
    parser.add_argument('--installed-python',type=Path,help='Clean Python 3.14 environment with the reviewed private wheels; requires --browser')
    parser.add_argument('--browser',action='store_true',help='Actual Chromium, HTTPS issuer and BFF/native intake proof; requires Docker, Node and built frontend')
    parser.add_argument('--remote-intake-fixture',action='store_true',help='Join the installed real-issuer browser with an authored Hrana peer; never managed-provider evidence')
    parser.add_argument('--postgres-bin',type=Path,help='Directory containing a matching postgres, initdb and pg_ctl')
    args=parser.parse_args()
    if args.installed_python and not args.browser: parser.error('--installed-python requires --browser')
    if args.remote_intake_fixture and not (args.browser and args.installed_python): parser.error('--remote-intake-fixture requires --browser and --installed-python')
    # Keep the venv launcher path: resolving its symlink would select system Python.
    installed_python=args.installed_python.absolute() if args.installed_python else None
    gateplane=args.gateplane_root.resolve()
    output=args.output.resolve()
    if output.exists(): parser.error('Choose a new report path; preserve previous evidence')
    runtime=source_identity(gateplane,args.gateplane_runtime_commit)
    product_commit=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    product=source_identity(ROOT,product_commit)
    os.environ.update(APP_ENV='test',AWS_SECRETS_MANAGER_ENABLED='false')
    if args.browser and not installed_python:
        subprocess.run(['pnpm','--dir','frontend','run','build'],cwd=ROOT,check=True,
                       stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
    pg_ctl=str(args.postgres_bin/'pg_ctl') if args.postgres_bin else shutil.which('pg_ctl')
    initdb=str(args.postgres_bin/'initdb') if args.postgres_bin else shutil.which('initdb')
    assert pg_ctl and initdb,'Disposable PostgreSQL tools required'
    with tempfile.TemporaryDirectory(prefix='gtm-access-conformance-') as folder:
        temp=Path(folder);data=temp/'postgres';staged=temp/'proof.json'
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        subprocess.run([initdb,'-D',str(data),'--auth=trust','--username=gtm_test'],check=True,capture_output=True)
        original_directory=Path.cwd()
        try:
            subprocess.run([pg_ctl,'-D',str(data),'-l',str(temp/'postgres.log'),'-o',f'-h 127.0.0.1 -p {port} -F','-w','start'],check=True,capture_output=True)
            os.environ['TEST_DATABASE_URL']=f'postgresql+asyncpg://gtm_test@127.0.0.1:{port}/postgres'
            os.chdir(gateplane)
            if args.browser:
                from gateplane_browser_consumer import prove_browser
                asyncio.run(prove_browser(gateplane, staged, temp, GATEPLANE_COMMIT, installed_python=installed_python, remote_intake_fixture=args.remote_intake_fixture))
            else:
                asyncio.run(prove(gateplane,staged,temp))
            result=json.loads(staged.read_text())
            if result['product_commit'] != product_commit or result['gateplane_commit'] != GATEPLANE_COMMIT:
                raise ValueError('Proof source identity changed')
        finally:
            os.chdir(original_directory)
            subprocess.run([pg_ctl,'-D',str(data),'-m','immediate','-w','stop'],check=True,capture_output=True)
    if source_identity(gateplane,args.gateplane_runtime_commit) != runtime or source_identity(ROOT,product_commit) != product:
        raise ValueError('Source changed during the conformance run')
    result.update(gateplane_runtime_commit=runtime['source_commit'],
        gateplane_runtime_tree=runtime['source_tree'],gateplane_package_commit=GATEPLANE_COMMIT)
    with output.open('x') as report:
        report.write(json.dumps(result,indent=2)+'\n')
    mode='Installed real-browser' if installed_python else 'Source real-browser' if args.browser else 'Synthetic-protocol'
    print(mode+' Gateplane consumer proof passed; redacted report: '+str(output))


if __name__=='__main__':main()
