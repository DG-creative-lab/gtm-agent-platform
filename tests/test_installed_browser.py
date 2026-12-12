"""Operator configuration and async-worker boundary, without optional packages."""
import asyncio
from contextlib import contextmanager
import json
import os
from pathlib import Path
import tempfile
from threading import Thread
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from acquisition.application import AccessUnavailable, AccessDenied, InvalidCredential
from acquisition.adapters.installed_browser import InstalledBrowser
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


class BrowserInvalid(Exception):pass
class BrowserDenied(Exception):pass
class BrowserUnavailable(Exception):pass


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
