"""Operator configuration and async-worker boundary, without optional packages."""
import asyncio
from contextlib import contextmanager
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
