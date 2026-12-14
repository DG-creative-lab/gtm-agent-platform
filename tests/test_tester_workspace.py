"""Browser-proof authority, real native writes, restarts and commit faults.

The identity and Gateplane peers are authored resources, not deployed services.
"""
import asyncio
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from tester_browser_fixture import fixture, request


class TesterWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.app, self.peer, self.db, self.sessions, self.compose = fixture(self.root, 'https://tester.example.test')
        self.addCleanup(self.peer.close)
        status, self.session = self.call()
        self.assertEqual(status, 200)

    def call(self, **kw):
        return asyncio.run(request(self.app, **kw))

    def command(self, operation='companies.save', arguments=None, **kw):
        arguments = arguments or {'payload': {'request_id':'save', 'id':None, 'expected_revision':0,
            'draft':{'company_name':'Aster'}}}
        return self.call(path='/api/tester/commands', csrf='csrf-a', body={
            'operation':operation, 'arguments':arguments, 'expected_scope':self.session['scope_id']}, **kw)

    def rows(self):
        with self.db.connect() as c:
            return c.execute('SELECT * FROM intake_requests').fetchall()

    def change(self, **values):
        records = self.sessions.records()
        records['a'].update(values)
        self.sessions.path.write_text(json.dumps(records))

    def test_session_never_returns_human_service_or_provider_proof(self):
        value = json.dumps(self.session)
        self.assertEqual(set(self.session), {'scope_id','store_id','actor','csrf_token','preparation_enabled'})
        self.assertIs(self.session['preparation_enabled'],True)
        self.assertNotIn('human-a', value)
        self.assertNotIn('service-a', value)
        self.assertNotIn('credential', value)
        self.assertNotIn('local-operator', value)

    def test_csrf_host_origin_bearer_and_browser_scope_cannot_replace_cookie_authority(self):
        before = self.rows()
        for extra in ([(b'authorization', b'Bearer human-a')], [(b'x-workspace-token',b'local')],
                      [(b'host',b'other.test')], [(b'origin',b'https://other.test')]):
            with self.subTest(extra=extra):
                self.assertIn(self.command(extra=extra)[0], (400,403))
        self.assertEqual(self.call(path='/api/tester/commands', body={})[0],400)
        self.assertEqual(self.call(cookie='offline_session=unknown')[0],401)
        self.assertEqual(self.command(cookie='offline_session=b')[0],403)
        self.assertEqual(self.rows(), before)

    def test_lost_reply_reopens_original_receipt_in_fresh_composition_without_another_write(self):
        status, first = self.command()
        self.assertEqual(status,200,first)
        before = self.rows()
        self.app = self.compose()
        status, again = self.command()
        self.assertEqual(status,200,again)
        self.assertEqual(first['snapshot'],again['snapshot'])
        self.assertTrue(again['replayed'])
        self.assertEqual(self.rows(),before)
        self.change(credential='human-b')
        self.assertIn(self.command()[0],(401,403,409))
        self.assertEqual(self.rows(),before)

    def test_revocation_expiry_replacement_and_dependency_failure_preserve_receipts(self):
        self.assertEqual(self.command()[0],200)
        before=self.rows()
        original=self.sessions.path.read_text()
        for change,status in (({'revoked':True},401),({'expires_at':time.time()-1},401),
                ({'csrf':'replacement'},403),({'unavailable':True},503)):
            with self.subTest(change=change):
                self.sessions.path.write_text(original)
                self.change(**change)
                self.assertEqual(self.command()[0],status)
                self.assertEqual(self.rows(),before)
        self.sessions.path.write_text(original)
        self.assertEqual(self.command()[0],200)

    def test_logout_during_gateplane_decision_rolls_back_before_native_commit(self):
        def revoke(path,value):
            if path.endswith('/decisions'):
                self.change(revoked=True)
            return value
        self.peer.before_reply=revoke
        self.assertEqual(self.command()[0],401)
        self.assertEqual(self.rows(),[])

    def test_session_expiry_during_slow_authority_reply_cannot_extend_its_deadline(self):
        self.change(expires_at=time.time()+0.15)
        def slow(path,value):
            if path.endswith('/decisions'):
                time.sleep(0.2)
            return value
        self.peer.before_reply=slow
        self.assertIn(self.command()[0],(401,503))
        self.assertEqual(self.rows(),[])

    def test_revocation_after_native_staging_rolls_back(self):
        from acquisition.adapters.sqlite.tester_access import TesterDatabase
        original = TesterDatabase.verify
        owner = self
        staged = []
        def verify(wrapper, connection):
            original(wrapper, connection)
            rows = connection.execute('SELECT * FROM intake_requests').fetchall()
            if rows:
                staged.extend(rows)
                owner.change(revoked=True)
        with patch.object(TesterDatabase, 'verify', verify):
            self.assertEqual(self.command()[0],401)
        self.assertEqual(len(staged),1)
        self.assertEqual(self.rows(),[])

    def test_revocation_after_commit_withholds_response_then_recovers_original_request(self):
        native = self.app.application.applications
        invoke = native.invoke
        def revoke(*args):
            result = invoke(*args)
            self.change(revoked=True)
            return result
        with patch.object(native, 'invoke', side_effect=revoke):
            self.assertEqual(self.command()[0],401)
        before = self.rows()
        self.assertEqual(len(before),1)
        self.change(revoked=False)
        self.app = self.compose()
        status, receipt = self.command()
        self.assertEqual(status,200,receipt)
        self.assertTrue(receipt['replayed'])
        self.assertEqual(self.rows(),before)

    def test_model_dispatch_loopback_and_private_static_paths_remain_absent(self):
        self.assertEqual(self.command(operation='emails.generate')[0],403)
        for path in ('/index.html','/tester.html','/../AGENTS.md','/api/intake/companies','/api/state'):
            self.assertEqual(self.call(path=path,method='GET')[0],404)
        self.assertEqual(self.rows(),[])

    def test_committed_conflicting_request_never_claims_non_admission(self):
        self.assertEqual(self.command()[0],200)
        before=self.rows()
        status,value=self.command(arguments={'payload':{'request_id':'save','id':None,
            'expected_revision':0,'draft':{'company_name':'Changed inputs'}}})
        self.assertEqual(status,409,value)
        self.assertNotIn('intake_not_saved',value)
        self.assertEqual(self.rows(),before)
        self.assertTrue(self.command()[1]['replayed'])

    def test_stale_context_refusal_proves_absence_then_accepts_a_fresh_review(self):
        self.app, peer, *_ = fixture(self.root, 'https://tester.example.test', seed=True)
        self.addCleanup(peer.close)
        ids=json.loads((self.root/'seed.json').read_text())
        def preview():
            status,value=self.command('contexts.preview',{'brief_id':ids['brief'],'brief_revision':1})
            self.assertEqual(status,200,value)
            return value
        def payload(value,key):
            return {'request_id':key,'brief_id':ids['brief'],'brief_revision':1,'preview_id':value['id'],
                'expected_context_revision':value['context_revision'],'selected_claim_ids':[value['claims'][0]['id']],
                'include_description':False,'include_cta':True,'review_days':7,'review_note':'Exact source review.',
                'issues':[],'confirmed':True}
        old=preview()
        self.assertEqual(self.command('contexts.confirm',{'payload':payload(old,'winner')})[0],200)
        status,value=self.command('contexts.confirm',{'payload':payload(old,'stale')})
        self.assertEqual(status,409,value)
        self.assertTrue(value['context_not_saved'])
        self.assertEqual(value['store_id'],self.session['store_id'])
        with self.db.connect() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM preparation_contexts').fetchone()[0],2)
            self.assertIsNone(connection.execute("SELECT 1 FROM preparation_contexts WHERE request_id='stale'").fetchone())
        self.assertEqual(self.command('contexts.confirm',{'payload':payload(preview(),'fresh')})[0],200)


class RemoteBrowserWorkspaceTests(unittest.TestCase):
    def setUp(self):
        from test_remote_tester_access import RemoteTesterAccessTests
        # Reuse the authored Hrana wire and its real persistent SQLite store.
        RemoteTesterAccessTests.setUp(self)
        from tester_browser_fixture import FixtureSessions
        self.proof_file = Path(self.temp.name) / 'browser-proof.json'
        self.proof_file.write_text(json.dumps({'a':{'credential':'human-a', 'csrf':'csrf-a',
            'expires_at':time.time()+3600}}))
        self.sessions = FixtureSessions(self.proof_file)
        self.static = Path(self.temp.name) / 'static'
        self.static.mkdir()
        (self.static / 'tester.html').write_text('<!doctype html><title>Authored tester asset</title>')
        (self.static / 'mark.svg').write_text('<svg xmlns="http://www.w3.org/2000/svg"/>')
        self.wrap()
        self.session = asyncio.run(request(self.app))[1]

    def transport(self):
        from test_remote_tester_access import RemoteTesterAccessTests
        return RemoteTesterAccessTests.transport(self)

    def compose(self, label='a', **options):
        from test_remote_tester_access import RemoteTesterAccessTests
        return RemoteTesterAccessTests.compose(self, label, **options)

    def wrap(self):
        from acquisition.adapters.http.tester_access import TesterWorkspaceASGI
        self.app = TesterWorkspaceASGI(self.apps['a'].application, sessions=self.sessions,
            store_id=self.bindings['a'].store_id, origin='https://tester.example.test', environment='test',
            frontend_dist=self.static)

    def command(self):
        return asyncio.run(request(self.app, '/api/tester/commands', csrf='csrf-a', body={
            'operation':'companies.save', 'arguments':{'payload':{'request_id':'browser-save','id':None,
                'expected_revision':0,'draft':{'company_name':'Remote synthetic company'}}},
            'expected_scope':self.session['scope_id']}))

    def installed(self,binding=None,storage=None):
        from dataclasses import asdict
        import shutil
        from types import SimpleNamespace
        from acquisition import bootstrap
        from acquisition.adapters.gateplane import GateplaneHTTP
        binding=binding or self.bindings['a']
        assets=Path(self.temp.name)/'candidate/_assets/frontend'
        shutil.copytree(self.static,assets,dirs_exist_ok=True)
        browser=SimpleNamespace(profile=SimpleNamespace(application=SimpleNamespace(
            id=binding.application_id,issuer=binding.issuer),origin='https://localhost:18768'),
            credential=lambda:'service-a',tls=None,resolve=self.sessions.resolve,check=self.sessions.check)
        settings={'schema_version':2,'environment':'test','binding':asdict(binding),
            'storage':storage or {'kind':'libsql-hrana-v3','url':self.settings['url']},
            'gateplane_origin':'https://gateplane.example.test','listen':{'port':18768}}
        http=GateplaneHTTP(self.peer.endpoint,browser.credential,environment='test')
        with self.transport(),patch.object(bootstrap,'__file__',str(assets.parents[1]/'bootstrap.py')), \
                patch('acquisition.adapters.installed_browser.InstalledBrowser',return_value=browser), \
                patch('acquisition.adapters.installed_browser.InstalledAccessHTTP',return_value=http):
            return bootstrap.build_installed_tester_browser(settings,{'database_token':self.settings['token']})

    def test_installed_remote_profile_recovers_original_intake_without_enabling_preparation(self):
        self.app=self.installed()
        status,self.session=asyncio.run(request(self.app))
        self.assertEqual(status,200)
        self.assertIs(self.session['preparation_enabled'],False)
        status,first=self.command()
        self.assertEqual(status,200,first)
        self.app=self.installed()
        status,replay=self.command()
        self.assertEqual(status,200,replay)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['snapshot'],first['snapshot'])
        for operation in ('contexts.preview','emails.prepare','emails.export','outcomes.list'):
            status,_=asyncio.run(request(self.app,'/api/tester/commands',csrf='csrf-a',body={
                'operation':operation,'arguments':{},'expected_scope':self.session['scope_id']}))
            self.assertEqual(status,403)
        records=self.sessions.records();records['a']['credential']='human-b'
        self.proof_file.write_text(json.dumps(records))
        self.assertIn(self.command()[0],(401,403,409))
        with self.database.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM intake_requests').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM intake_company_revisions').fetchone()[0],1)
            self.assertEqual(db.execute('SELECT count(*) FROM model_calls').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT count(*) FROM review_commands').fetchone()[0],0)

    def test_installed_remote_startup_does_not_migrate_provision_or_fall_back_locally(self):
        from dataclasses import replace
        from acquisition.adapters.turso import RemoteUnavailable
        observed=[]
        self.wire.before_execute=lambda connection,sql:observed.append(sql)
        with patch('acquisition.adapters.sqlite.database.Database.existing',side_effect=AssertionError('Local fallback')):
            self.installed()
            before=len(observed)
            with self.assertRaises(ValueError):self.installed(storage={'kind':'sqlite','url':self.settings['url']})
            self.assertEqual(len(observed),before)
            with self.assertRaises(ValueError):self.installed(replace(self.bindings['a'],store_id='foreign-store'))
            with patch('acquisition.adapters.turso.transport.Http.__call__',side_effect=RemoteUnavailable('Authored outage')):
                with self.assertRaises(RemoteUnavailable):self.installed()
        self.wire.before_execute=None
        self.assertTrue(observed)
        self.assertTrue(all(sql.lstrip().upper().startswith(('SELECT','PRAGMA')) for sql in observed),observed)
        with self.database.connect() as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0],29)
            self.assertEqual(db.execute('SELECT count(*) FROM intake_requests').fetchone()[0],0)

    def test_session_deadline_reaches_remote_sql_commit_guard_after_staging(self):
        self.proof_file.write_text(json.dumps({'a':{'credential':'human-a','csrf':'csrf-a',
            'expires_at':time.time()+1}}))
        native=self.app.application.applications
        original=native.guard_commit
        staged=[]
        def delay(connection, window):
            staged.extend(connection.execute('SELECT * FROM intake_requests').fetchall())
            time.sleep(1.1)
            original(connection, window)
        with patch.object(native,'guard_commit',side_effect=delay):
            self.assertEqual(self.command()[0],503)
        self.assertEqual(len(staged),1)
        with self.database.connect() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM intake_requests').fetchone()[0],0)

    def test_fresh_remote_composition_reconciles_original_native_command(self):
        status, first=self.command()
        self.assertEqual(status,200,first)
        self.apps['a']=self.compose()
        self.wrap()
        status, replay=self.command()
        self.assertEqual(status,200,replay)
        self.assertTrue(replay['replayed'])
        self.assertEqual(replay['snapshot'],first['snapshot'])
        with self.database.connect() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM intake_requests').fetchone()[0],1)
