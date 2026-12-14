"""Gateplane-authorized intake across independent Hrana sessions.

The authority peer and SQL transport are offline fixtures. Native SQLite rows,
not API status alone, are the oracle for isolation, rollback and exact recovery.
"""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import asdict, replace
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from acquisition.adapters.gateplane import TesterBinding
from acquisition.adapters.turso import RemoteUnavailable
from acquisition.bootstrap import build_tester_access, provision_tester_access
from acquisition.contracts import Conflict
from test_tester_access import Peer, asgi_request, stamp
from turso_wire import Wire
from scripts.hosting_probe import NOW


class RemoteTesterAccessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'remote.sqlite'
        self.wire = Wire(self.path)
        self.addCleanup(self.wire.close)
        self.database = self.wire.database(True,clock=lambda:NOW)
        self.peer = Peer()
        self.addCleanup(self.peer.close)
        self.settings = {'url': 'https://example.turso.io', 'token': 'test-only'}
        with self.database.connect() as connection:
            store_id = connection.execute('SELECT id FROM application_store_identity').fetchone()[0]
        self.bindings, self.apps = {}, {}
        for index, label in enumerate(('a', 'b'), 1):
            def uid(suffix):
                return f'00000000-0000-0000-000{index}-{suffix:012d}'
            binding = TesterBinding('acquisition', uid(1), uid(2), uid(3),
                'remote-' + label, store_id, 'https://issuer.example.test', 'tester', 'native-db')
            self.bindings[label] = binding
            self.peer.bindings['Bearer service-' + label] = binding
            self.peer.tokens['human-' + label] = {'schema_version': 1, **binding.scope(),
                'actor': {'kind': 'human', 'principal_id': uid(4), 'delegator_id': None, 'grant_id': None},
                'external_identity': {'issuer': binding.issuer, 'subject': 'subject-' + label},
                'session_id': 'session-' + label, 'credential_expires_at': stamp(time.time() + 3600)}
            with self.transport():
                provision_tester_access(None, binding, remote_storage=self.settings)
            self.apps[label] = self.compose(label)

    def transport(self):
        return patch('acquisition.adapters.turso.database.Http', return_value=self.database.send)

    def compose(self, label='a', **options):
        with self.transport():
            return build_tester_access(None, self.bindings[label], endpoint=self.peer.endpoint,
                control_credential=lambda: 'service-' + label, origin='https://tester.example.test',
                environment='test', remote_storage=self.settings, **options)

    def call(self, operation, arguments, label='a', **options):
        return asyncio.run(asgi_request(self.apps[label], 'human-' + label, operation, arguments, **options))

    def save(self, key='company', label='a', **options):
        return self.call('companies.save', {'payload': {'request_id': key, 'id': None,
            'expected_revision': 0, 'draft': {'company_name': 'Company ' + label}}}, label, **options)

    def rows(self, table):
        with closing(sqlite3.connect(self.path)) as database:
            return database.execute('SELECT * FROM ' + table).fetchall()

    def test_fresh_instances_reopen_exact_company_and_brief_in_the_original_scope(self):
        status, company = self.save()
        self.assertEqual(status, 200, company)
        command = {'payload': {'request_id': 'brief', 'id': None, 'expected_revision': 0,
            'draft': {'company_id': company['snapshot']['id'], 'company_revision': 1,
                'objective': 'Explore reviewed email proposals', 'channels': ['email']}}}
        status, brief = self.call('briefs.save', command)
        self.assertEqual(status, 200, brief)
        self.apps['a'] = self.compose()
        self.assertEqual(self.call('companies.get', {'id': company['snapshot']['id'], 'revision': 1}),
            (200, company['snapshot']))
        self.assertEqual(self.call('briefs.get', {'id': brief['snapshot']['id'], 'revision': 1}),
            (200, brief['snapshot']))
        self.assertEqual(self.call('briefs.get', {'id': brief['snapshot']['id'], 'revision': None}, 'b')[0], 404)
        self.assertEqual(len(self.rows('intake_requests')), 2)

    def test_fresh_process_reopens_the_same_remote_company(self):
        status, company = self.save()
        self.assertEqual(status, 200, company)
        # Only disposable fixture credentials cross this subprocess boundary.
        program = '''import asyncio,json,sys
from unittest.mock import patch
from acquisition.adapters.gateplane import TesterBinding
from acquisition.adapters.turso.transport import Http
from acquisition.bootstrap import build_tester_access
from test_tester_access import asgi_request
http=Http('https://example.turso.io','test-only')
http.url=sys.argv[1]
with patch('acquisition.adapters.turso.database.Http',return_value=http):
 app=build_tester_access(None,TesterBinding(**json.loads(sys.argv[2])),endpoint=sys.argv[3],
  control_credential=lambda:'service-a',origin='https://tester.example.test',environment='test',
  remote_storage={'url':'https://example.turso.io','token':'test-only'})
status,result=asyncio.run(asgi_request(app,'human-a','companies.get',{'id':sys.argv[4],'revision':1}))
print(json.dumps({'status':status,'result':result}))
'''
        import os
        result = subprocess.run([sys.executable, '-c', program, self.database.send.url,
            json.dumps(asdict(self.bindings['a'])), self.peer.endpoint, company['snapshot']['id']],
            env={**os.environ, 'PYTHONPATH': 'src:tests'}, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'status': 200, 'result': company['snapshot']})

    def test_original_scope_rejects_other_workspace_and_actor_before_writes(self):
        status, context = asyncio.run(asgi_request(self.apps['a'], 'human-a', 'companies.save', {},
            path='/api/tester/context', raw=b'{"operation":"companies.save"}'))
        self.assertEqual(status, 200, context)
        scope = context['scope_id']
        self.assertEqual(self.save(label='b', expected_scope=scope)[0], 409)
        self.peer.tokens['human-a']['actor']['principal_id'] = 'another-authorized-human'
        self.assertEqual(self.save(expected_scope=scope)[0], 409)
        self.assertEqual(self.rows('intake_requests'), [])
        self.assertEqual(self.rows('intake_company_revisions'), [])

    def test_revocation_and_outage_at_commit_roll_back_native_history(self):
        for failure, expected in (('denied', 403), ('unavailable', 503)):
            with self.subTest(failure=failure):
                self.peer.decisions = 0
                def fail(path, count):
                    if path.endswith('/decisions') and count == 1:
                        setattr(self.peer, failure, True)
                self.peer.before_reply = fail
                self.assertEqual(self.save(key=failure)[0], expected)
                self.assertEqual(self.rows('intake_company_revisions'), [])
                self.assertEqual(self.rows('intake_requests'), [])
                setattr(self.peer, failure, False)
        self.peer.before_reply = None
        self.assertEqual(self.save()[0], 200)
        self.peer.tokens['human-a']['credential_expires_at'] = stamp(time.time() - 10)
        self.assertEqual(self.call('companies.list', {'after_id': '', 'limit': 50})[0], 503)

    def test_expired_local_window_never_dispatches_commit(self):
        native = self.apps['a'].application.applications
        authority = self.apps['a'].application.authority
        ticks = [0.0]
        authority.monotonic = lambda: ticks[0]
        transaction = native.database.transaction
        @contextmanager
        def delayed():
            with transaction() as connection:
                yield connection
                ticks[0] += 10
        with patch.object(native.database, 'transaction', delayed):
            self.assertEqual(self.save()[0], 503)
        self.assertEqual(self.rows('intake_requests'), [])

    def test_sql_clock_fences_expired_or_future_window_after_client_check(self):
        # Move only the database's clock at the final guarded SQL step. The
        # independent SQLite clock oracle evaluates ordinary date expressions.
        for index, offset in enumerate(('+10 seconds', '-10 seconds')):
            with self.subTest(offset=offset):
                observed = []
                def shift(connection, sql):
                    if sql.startswith('SELECT CASE WHEN julianday'):
                        observed.append(sql)
                        def clock(*args):
                            with closing(sqlite3.connect(':memory:')) as reference:
                                if args == ('now',):
                                    return reference.execute("SELECT julianday('now', ?)", (offset,)).fetchone()[0]
                                return reference.execute('SELECT julianday(?, ?)', args).fetchone()[0]
                        connection.create_function('julianday', -1, clock)
                self.wire.before_execute = shift
                self.assertEqual(self.save(key='clock-' + str(index))[0], 503)
                self.assertEqual(len(observed), 1)
                self.assertEqual(self.rows('intake_requests'), [])
                self.assertEqual(self.rows('intake_company_revisions'), [])
        self.wire.before_execute = None
        self.assertEqual(self.save()[0], 200)

    def test_transport_delay_cannot_extend_the_final_decision_window(self):
        original = self.database.send
        guarded = []
        def short_window(path, value):
            return value | {'valid_for_ms': 800} if path.endswith('/decisions') else value
        self.peer.override = short_window
        def delay(payload):
            if any(step['stmt']['sql'] == 'COMMIT' for request in payload['requests']
                    for step in request.get('batch', {}).get('steps', [])):
                guarded.append(payload)
                time.sleep(1)
            return original(payload)
        self.apps['a'].application.applications.database.send = delay
        self.assertEqual(self.save()[0], 503)
        self.assertEqual(len(guarded), 1)
        self.assertEqual(self.rows('intake_requests'), [])
        self.assertEqual(self.rows('intake_company_revisions'), [])

    def test_lost_commit_ack_reconciles_exact_request_after_fresh_opening(self):
        original = self.database.send
        commits = []
        def lose(payload):
            result = original(payload)
            if any(step['stmt']['sql'] == 'COMMIT' for request in payload['requests']
                    for step in request.get('batch', {}).get('steps', [])):
                commits.append(payload)
                raise RemoteUnavailable('Lost fixture acknowledgement')
            return result
        native = self.apps['a'].application.applications
        native.database.send = lose
        status, failure = self.save()
        self.assertEqual(status, 503, failure)
        self.assertEqual(len(commits), 1)
        self.assertEqual(len(self.rows('intake_requests')), 1)
        self.assertNotIn('test-only', json.dumps(failure))
        self.assertEqual(failure['recovery'], 'reconcile_original_request')
        self.apps['a'] = self.compose()
        status, receipt = self.save()
        self.assertEqual(status, 200, receipt)
        self.assertTrue(receipt['replayed'])
        self.assertEqual(len(self.rows('intake_requests')), 1)
        self.assertEqual(len(self.rows('intake_company_revisions')), 1)
        changed = {'payload': {'request_id': 'company', 'id': None, 'expected_revision': 0,
            'draft': {'company_name': 'Changed inputs'}}}
        self.assertEqual(self.call('companies.save', changed)[0], 409)
        self.peer.denied = True
        self.assertEqual(self.save()[0], 403)

    def test_duplicate_remote_commands_converge_without_replacing_history(self):
        with ThreadPoolExecutor(2) as workers:
            results = list(workers.map(lambda _: self.save(), range(2)))
        self.assertEqual([status for status, _ in results], [200, 200])
        self.assertEqual(results[0][1]['snapshot'], results[1][1]['snapshot'])
        self.assertEqual(sorted(value['replayed'] for _, value in results), [False, True])
        self.assertEqual(len(self.rows('intake_requests')), 1)

    def test_remote_composition_does_not_enable_outcomes_generation_or_review(self):
        self.peer.calls.clear()
        for operation in ('outcomes.list', 'outcomes.command', 'emails.decision', 'conversations.resume'):
            self.assertEqual(self.call(operation, {})[0], 403)
        self.assertEqual(self.peer.calls, [])
        for table in ('intake_requests', 'model_calls', 'runs', 'learning_events', 'review_actors'):
            self.assertEqual(self.rows(table), [])

    def test_startup_refuses_missing_mapping_wrong_store_or_hosted_activation(self):
        original = self.database.send
        requests = []
        def observe(payload):
            requests.append(payload)
            return original(payload)
        options = dict(endpoint=self.peer.endpoint, control_credential=lambda: 'service-a',
            origin='https://tester.example.test', remote_storage=self.settings)
        with patch('acquisition.adapters.turso.database.Http', return_value=observe):
            with self.assertRaises(ValueError):
                build_tester_access(None, self.bindings['a'], environment='production', **options)
            with self.assertRaises(ValueError):
                build_tester_access(self.path, self.bindings['a'], environment='test', **options)
            self.assertEqual(requests, [])
            for binding in (replace(self.bindings['a'], store_id='another-store'),
                    replace(self.bindings['a'], organization='not-provisioned')):
                with self.assertRaises((ValueError, Conflict)):
                    build_tester_access(None, binding, environment='test', **options)
        self.assertEqual(self.rows('intake_requests'), [])
        self.assertEqual(len(self.rows('tester_workspace_bindings')), 2)


if __name__ == '__main__':
    unittest.main()
