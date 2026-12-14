"""Operator configuration and async-worker boundary, without optional packages."""
import asyncio
from contextlib import contextmanager, redirect_stdout
import io
import json
import os
from pathlib import Path
import tempfile
import subprocess
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from acquisition.application import AccessUnavailable, AccessDenied, InvalidCredential
from acquisition.adapters.installed_browser import GATEPLANE_COMMIT, InstalledBrowser, require_versions
from acquisition.tester_configuration import load_configuration


class ConfigurationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ('native.sqlite','tls.crt','tls.key'):
            (self.root/name).write_bytes(b'authored configuration boundary fixture')
        self.payload = {'schema_version':1,'environment':'test','binding':{},'profile':{},
            'database':str(self.root/'native.sqlite'),'gateplane_origin':'https://gateplane.test',
            'control_client_id':'control','listen':{'host':'127.0.0.1','port':18768,
                'certfile':str(self.root/'tls.crt'),'keyfile':str(self.root/'tls.key')},
            'secrets':{name:'TEST_'+name.upper() for name in ('human_client_secret','control_client_secret','redis_url','redis_encryption_key')}}
        environment={'APP_ENV':'test', **{name:'authored-secret' for name in self.payload['secrets'].values()}}
        environment['TEST_REDIS_URL']='redis://127.0.0.1:26380/0'
        self.patch=patch.dict(os.environ,environment,clear=True);self.patch.start();self.addCleanup(self.patch.stop)

    def load(self):
        path=self.root/'operator.json';path.write_text(json.dumps(self.payload));return load_configuration(path)

    def test_secret_references_resolve_only_for_explicit_local_profile(self):
        settings,secrets=self.load()
        self.assertEqual(settings['secrets']['human_client_secret'],'TEST_HUMAN_CLIENT_SECRET')
        self.assertEqual(secrets['human_client_secret'],'authored-secret')
        self.assertNotIn('authored-secret',json.dumps(settings))
        for change in ({'schema_version':True},{'environment':'production'},{'actor':'browser-actor'}):
            original=dict(self.payload);self.payload.update(change)
            with self.assertRaises(ValueError):self.load()
            self.payload=original
        del os.environ['APP_ENV']
        with self.assertRaises(ValueError):self.load()

    def test_startup_configuration_cannot_provision_missing_or_memory_store(self):
        for path in (str(self.root/'missing.sqlite'),':memory:'):
            self.payload['database']=path
            with self.assertRaises(ValueError):self.load()
        self.assertFalse((self.root/'missing.sqlite').exists())

    def test_public_listener_plain_remote_redis_or_literal_secrets_are_rejected(self):
        self.payload['listen']['host']='0.0.0.0'
        with self.assertRaises(ValueError):self.load()
        self.payload['listen']['host']='127.0.0.1'
        os.environ['TEST_REDIS_URL']='redis://remote.example.test/0'
        with self.assertRaises(ValueError):self.load()
        os.environ['TEST_REDIS_URL']='rediss://remote.example.test/0'
        self.load()
        self.payload['secrets']['human_client_secret']='literal secret'
        with self.assertRaises(ValueError):self.load()

    def test_duplicate_nonfinite_and_oversized_configuration_fail_closed(self):
        path=self.root/'invalid.json'
        for raw in ('{"schema_version":1,"schema_version":1}','{"x":NaN}',' '*65537):
            path.write_text(raw)
            with self.assertRaises(ValueError):load_configuration(path)

    def remote_profile(self):
        self.payload['schema_version']=2
        del self.payload['database']
        self.payload['storage']={'kind':'libsql-hrana-v3','url':'https://example.turso.io'}
        self.payload['secrets']['database_token']='TEST_DATABASE_TOKEN'
        os.environ['TEST_DATABASE_TOKEN']='authored-database-secret'

    def test_remote_intake_configuration_keeps_database_credentials_server_side(self):
        self.remote_profile()
        settings,secrets=self.load()
        self.assertNotIn('database',settings)
        self.assertEqual(settings['storage'],{'kind':'libsql-hrana-v3','url':'https://example.turso.io'})
        self.assertEqual(secrets['database_token'],'authored-database-secret')
        self.assertNotIn('authored-database-secret',json.dumps(settings))
        del os.environ['TEST_DATABASE_TOKEN']
        with self.assertRaises(ValueError):self.load()

    def test_storage_profiles_reject_ambiguity_inline_secrets_and_unsupported_activation(self):
        self.payload['storage']={'kind':'libsql-hrana-v3','url':'https://example.turso.io'}
        with self.assertRaises(ValueError):self.load()
        del self.payload['storage']
        self.remote_profile()
        original=json.loads(json.dumps(self.payload))
        for change in ({'database':str(self.root/'native.sqlite')},{'environment':'production'},
                {'storage':{'kind':'sqlite','url':'https://example.turso.io'}},
                {'storage':{'kind':'libsql-hrana-v3','url':'http://example.turso.io'}},
                {'storage':{'kind':'libsql-hrana-v3','url':'https://example.turso.io:0'}},
                {'storage':{'kind':'libsql-hrana-v3','url':'https://user:secret@example.turso.io'}},
                {'storage':{'kind':'libsql-hrana-v3','url':'https://example.turso.io/path'}}):
            with self.subTest(change=change):
                self.payload={**original,**change}
                with self.assertRaises(ValueError):self.load()
        self.payload=original
        self.payload['secrets']['database_token']='inline database secret'
        with self.assertRaises(ValueError):self.load()

    def valid_tls(self):
        subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256',
            '-nodes','-keyout',str(self.root/'tls.key'),'-out',str(self.root/'tls.crt'),
            '-days','1','-subj','/CN=localhost'],check=True,capture_output=True)

    def check_launcher(self):
        from acquisition.entrypoints.tester_browser import main
        self.load()
        with patch('sys.argv',['acquisition-tester','--config',str(self.root/'operator.json'),'--check']), \
                patch('acquisition.bootstrap.build_installed_tester_browser',return_value=SimpleNamespace(
                    identity_app=SimpleNamespace(package_provenance={}))), \
                patch('acquisition.tester_server.installed_identity',return_value={'source_commit':'reviewed'}):
            main()

    def test_check_rejects_invalid_tls_before_reporting_success(self):
        module=SimpleNamespace(__version__='0.37.0',run=lambda *a,**k:None)
        with patch.dict('sys.modules',{'uvicorn':module}), self.assertRaises(SystemExit) as error:
            self.check_launcher()
        self.assertEqual(error.exception.code,2)

    def test_check_rejects_missing_server_dependency_separately_from_tls(self):
        self.valid_tls()
        with patch.dict('sys.modules',{'uvicorn':None}), self.assertRaises(SystemExit) as error:
            self.check_launcher()
        self.assertEqual(error.exception.code,2)

    def test_listener_preflight_loads_pair_and_pinned_server_without_network(self):
        from acquisition.tester_server import validate_listener
        self.valid_tls()
        module=SimpleNamespace(__version__='0.37.0',run=lambda *a,**k:None)
        with patch.dict('sys.modules',{'uvicorn':module}):
            validate_listener(self.payload['listen'])
            module.__version__='0.36.0'
            with self.assertRaises(ValueError):validate_listener(self.payload['listen'])


class ConformanceSourceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory=Path(self.temp.name)
        self.root=self.directory/'source';self.root.mkdir()
        self.git('init','-q')
        self.git('config','user.name','DG-creative-lab')
        self.git('config','user.email','dessi.georgieva8@gmail.com')
        (self.root/'authority.txt').write_text('reviewed source')
        self.git('add','authority.txt');self.git('commit','-qm','Reviewed fixture')
        self.pin=self.git('rev-parse','HEAD')

    def git(self,*args):
        return subprocess.check_output(['git','-c','core.hooksPath=/dev/null','-c','commit.gpgsign=false',*args],
            cwd=self.root,text=True,stderr=subprocess.PIPE).strip()

    def test_exact_revision_is_required_even_when_a_merge_has_identical_bytes(self):
        from scripts.check_gateplane_consumer import source_identity
        identity=source_identity(self.root,self.pin)
        self.assertEqual(identity,{'source_commit':self.pin,'source_tree':self.git('rev-parse','HEAD^{tree}')})
        self.git('commit','--allow-empty','-qm','Tree-identical successor')
        successor=self.git('rev-parse','HEAD')
        self.assertEqual(identity['source_tree'],self.git('rev-parse','HEAD^{tree}'))
        with self.assertRaises(ValueError):source_identity(self.root,self.pin)
        self.assertEqual(source_identity(self.root,successor)['source_commit'],successor)
        for moving in ('HEAD','main',self.pin[:12]):
            with self.subTest(moving=moving),self.assertRaises(ValueError):source_identity(self.root,moving)

    def test_tracked_and_untracked_changes_cannot_produce_clean_source_evidence(self):
        from scripts.check_gateplane_consumer import source_identity
        tracked=self.root/'authority.txt';tracked.write_text('unreviewed source')
        with self.assertRaises(ValueError):source_identity(self.root,self.pin)
        tracked.write_text('reviewed source')
        unexpected=self.root/'unexpected.py';unexpected.write_text('untracked source')
        with self.assertRaises(ValueError):source_identity(self.root,self.pin)
        unexpected.unlink()
        self.assertEqual(source_identity(self.root,self.pin)['source_commit'],self.pin)

    def test_run_fences_source_changes_and_preserves_previous_evidence(self):
        from scripts import check_gateplane_consumer as proof
        real_run=subprocess.run
        fail_cleanup=False
        def command(args,*positional,**keywords):
            if Path(args[0]).name in {'initdb','pg_ctl'}:
                if fail_cleanup and args[-1] == 'stop':
                    if keywords.get('check'):raise subprocess.CalledProcessError(1,args)
                    return subprocess.CompletedProcess(args,1)
                return subprocess.CompletedProcess(args,0)
            return real_run(args,*positional,**keywords)
        socket=SimpleNamespace(bind=lambda address:None,getsockname=lambda:('127.0.0.1',15432))
        cwd=Path.cwd()
        with patch.object(proof,'ROOT',self.root), patch('subprocess.run',side_effect=command), \
                patch('socket.socket') as network,patch.dict(os.environ):
            network.return_value.__enter__.return_value=socket
            for changed,fail_cleanup in ((False,False),(True,False),(False,True)):
                selected=self.git('rev-parse','HEAD')
                target=self.directory/('cleanup.json' if fail_cleanup else 'changed.json' if changed else 'passed.json')
                async def observe(_gateplane,staged,_temporary):
                    staged.write_text(json.dumps({'gateplane_commit':proof.GATEPLANE_COMMIT,'product_commit':selected}))
                    self.assertFalse(target.exists())
                    if changed:self.git('commit','--allow-empty','-qm','Changed during proof')
                argv=['check_gateplane_consumer','--gateplane-root',str(self.root),
                    '--gateplane-runtime-commit',selected,'--output',str(target),
                    '--postgres-bin',str(self.directory/'fixture-only-tools')]
                captured=io.StringIO()
                with patch('sys.argv',argv),patch.object(proof,'prove',side_effect=observe),redirect_stdout(captured):
                    if changed or fail_cleanup:
                        with self.assertRaises(subprocess.CalledProcessError if fail_cleanup else ValueError):proof.main()
                        self.assertFalse(target.exists())
                        self.assertNotIn('proof passed',captured.getvalue())
                    else:
                        proof.main()
                        report=json.loads(target.read_text())
                        self.assertEqual(report['gateplane_runtime_commit'],selected)
                        self.assertEqual(report['gateplane_package_commit'],GATEPLANE_COMMIT)
                self.assertEqual(Path.cwd(),cwd)
            previous=self.directory/'passed.json';retained=previous.read_bytes()
            argv=['check_gateplane_consumer','--gateplane-root',str(self.root),'--output',str(previous)]
            with patch('sys.argv',argv),self.assertRaises(SystemExit) as error:proof.main()
            self.assertEqual(error.exception.code,2)
            self.assertEqual(previous.read_bytes(),retained)


class BrowserInvalid(Exception):pass
class BrowserDenied(Exception):pass
class BrowserUnavailable(Exception):pass


class PackageProvenanceTests(unittest.TestCase):
    def identities(self, client=GATEPLANE_COMMIT, browser=GATEPLANE_COMMIT):
        def identity(name, commit):
            return {'package':name,'version':'0.1.0','source_commit':commit,
                'manifest_sha256':'b'*64,'package_sha256':'c'*64}
        return {name:SimpleNamespace(__version__='0.1.0',build_identity=lambda n=name,c=commit:identity(n,c))
            for name,commit in (('gateplane-access-client',client),('gateplane-browser',browser))}

    def test_only_reviewed_build_is_accepted_for_client_and_browser(self):
        for browser in (False,True):
            for commit in (GATEPLANE_COMMIT,'ff4d0d8c419f0f8cde212823581584f0bad39209'):
                with self.subTest(browser=browser,commit=commit):
                    packages=self.identities(client=commit,browser=commit)
                    with patch.dict('sys.modules',{'gateplane_client':packages['gateplane-access-client'],
                            'gateplane_browser':packages['gateplane-browser'] if browser else None}):
                        if commit != GATEPLANE_COMMIT:
                            with self.assertRaises(ValueError):require_versions(browser=browser)
                        else:
                            report=require_versions(browser=browser)
                            expected={'gateplane-access-client','gateplane-browser'} if browser else {'gateplane-access-client'}
                            self.assertEqual(set(report),expected)
                            self.assertEqual({p['source_commit'] for p in report.values()},{GATEPLANE_COMMIT})

    def test_missing_or_mixed_build_provenance_is_rejected(self):
        packages=self.identities(browser='d'*40)
        with patch.dict('sys.modules',{'gateplane_client':packages['gateplane-access-client'],
                'gateplane_browser':packages['gateplane-browser']}):
            with self.assertRaises(ValueError):require_versions()
            del packages['gateplane-access-client'].build_identity
            with self.assertRaises(ImportError):require_versions()


@contextmanager
def owning_loop():
    loop=asyncio.new_event_loop()
    thread=Thread(target=loop.run_forever);thread.start()
    try:yield loop
    finally:loop.call_soon_threadsafe(loop.stop);thread.join();loop.close()


class BridgeTests(unittest.TestCase):
    def setUp(self):
        module=SimpleNamespace(BrowserInvalid=BrowserInvalid,BrowserDenied=BrowserDenied,BrowserUnavailable=BrowserUnavailable)
        patched=patch.dict('sys.modules',{'gateplane_browser':module});patched.start();self.addCleanup(patched.stop)
        self.bridge=InstalledBrowser.__new__(InstalledBrowser)
        self.bridge.loop=None

    def test_not_started_closed_or_owner_loop_never_blocks_or_dispatches(self):
        calls=[]
        async def work():calls.append('dispatched')
        with self.assertRaises(AccessUnavailable):self.bridge.call(work())
        async def owner():
            self.bridge.loop=asyncio.get_running_loop()
            with self.assertRaises(AccessUnavailable):self.bridge.call(work())
        asyncio.run(owner())
        with self.assertRaises(AccessUnavailable):self.bridge.call(work())
        self.assertEqual(calls,[])

    def test_worker_calls_same_proof_and_propagates_authority_failure(self):
        async def echo(value):return value
        async def refuse(error):raise error()
        original=object()
        with owning_loop() as loop:
            self.bridge.loop=loop
            self.assertIs(self.bridge.call(echo(original)),original)
            for upstream,native in ((BrowserInvalid,InvalidCredential),(BrowserDenied,AccessDenied),(BrowserUnavailable,AccessUnavailable)):
                with self.assertRaises(native):self.bridge.call(refuse(upstream))
