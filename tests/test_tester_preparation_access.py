"""Current human authority around native source review and exact email export.

The protocol peer is authored; real SQLite and Hrana transactions own the oracles.
No model gateway, local actor initialization or live issuer is part of this slice.
"""
import asyncio
import copy
import hashlib
import json
from dataclasses import asdict
from contextlib import contextmanager
import os
import subprocess
import sys
import time
import unittest
from unittest.mock import patch

from acquisition.adapters.sqlite.intake_email_reviews import SqliteIntakeEmailReviews
from acquisition.adapters.sqlite.intake_email import SqliteIntakeEmails
from acquisition.adapters.sqlite.preparation_context import SqlitePreparationContexts
from acquisition.adapters.sqlite.reviews import SqliteReviews
from acquisition.bootstrap import build_tester_access
from acquisition.application import AccessCheck, AccessWindow, AccessUnavailable
import test_tester_access as local
import test_remote_tester_access as remote


class PreparationJourney:
    def checked(self, operation, arguments, label='a', token=None):
        status, result = self.call(operation, arguments, label, token=token)
        self.assertEqual(status, 200, result)
        return result

    def provision_roles(self):
        database = getattr(self, 'db', None) or self.database
        for label in ('a', 'b'):
            binding = self.scopes[label] if hasattr(self, 'scopes') else self.bindings[label]
            principal = self.peer.tokens['human-' + label]
            actor = principal['actor']['principal_id']
            roles = SqliteReviews(database, time.time, None)
            roles.register_actor(binding.organization, actor, ('operator',))
            reviewer = copy.deepcopy(principal)
            reviewer['actor']['principal_id'] = 'reviewer-' + label
            reviewer['external_identity']['subject'] = 'reviewer-subject-' + label
            reviewer['session_id'] = 'reviewer-session-' + label
            self.peer.tokens['reviewer-' + label] = reviewer
            roles.register_actor(binding.organization, 'reviewer-' + label, ('reviewer',))

    def source(self, label='a'):
        brand = 'Aster' if label == 'a' else 'Birch'
        company = self.checked('companies.save', {'payload': {
            'request_id': 'company', 'id': None, 'expected_revision': 0,
            'draft': {'company_name': brand, 'product_name': brand + ' advice',
                'claims': [{'statement': brand + ' offers a retail advice package.',
                    'qualification': 'Subject to the published terms.',
                    'source_urls': ['https://' + brand.lower() + '.invalid/product']}],
                'official_cta': 'Read ' + brand + ' terms.',
                'cta_url': 'https://' + brand.lower() + '.invalid/terms',
                'source_urls': ['https://' + brand.lower() + '.invalid/product']}}}, label)['snapshot']
        brief = self.checked('briefs.save', {'payload': {
            'request_id': 'brief', 'id': None, 'expected_revision': 0,
            'draft': {'company_id': company['id'], 'company_revision': 1,
                'objective': 'Compare retail responses.', 'audience': 'UK retail businesses',
                'country': 'UK', 'currency': 'GBP', 'channels': ['email'],
                'budget_minor': 100, 'max_candidates': 1, 'contact_source': 'synthetic'}}}, label)['snapshot']
        preview = self.checked('contexts.preview', {'brief_id': brief['id'], 'brief_revision': 1}, label)
        command = {'request_id': 'review-inputs', 'brief_id': brief['id'], 'brief_revision': 1,
            'preview_id': preview['id'], 'expected_context_revision': preview['context_revision'],
            'selected_claim_ids': [preview['claims'][0]['id']], 'include_description': False,
            'include_cta': True, 'review_days': 7, 'review_note': 'Selected the exact source wording.',
            'issues': [], 'confirmed': True}
        context = self.checked('contexts.confirm', {'payload': command}, label)
        self.assertEqual(self.checked('contexts.request', {'request_id': 'review-inputs'}, label)['context'], context['context'])
        self.assertEqual(len(self.checked('contexts.history', {'brief_id': brief['id']}, label)['items']), 1)
        p = self.checked('emails.eligibility', {'context_request_id': 'review-inputs'}, label)
        self.assertEqual(p['blockers'], [])
        return company, brief, command, {'request_id': 'email', 'context_request_id': 'review-inputs',
            'preview_id': p['id'], 'evidence': {'reference_ids': [r['id'] for r in p['references']],
                'checked_on': p['checked_on'], 'review_days': 7,
                'note': 'Inspected official source wording and qualifications.',
                'confirmed_official_sources': True, 'confirmed_exact_wording': True},
            'confirmed_synthetic_preparation': True}

    def prepare(self, label='a'):
        source = self.source(label)
        result = self.checked('emails.prepare', {'payload': source[3]}, label)
        view = self.checked('emails.view', {'request_id': 'email'}, label)
        self.assertFalse(view['approval_valid'])
        self.assertEqual(view['batch'], result['batch'])
        return source, view

    def approve(self, view, label='a', *, key='approve', ttl=3600):
        return self.checked('emails.decision', {'payload': {'request_id': key,
            'preparation_request_id': 'email', 'subject_id': view['subject']['id'],
            'decision': 'approve', 'reason': 'Reviewed the exact complete synthetic batch.',
            'ttl_seconds': ttl}}, label, token='reviewer-' + label)

    def export(self, view, approval, label='a'):
        command = {'request_id': 'export', 'preparation_request_id': 'email',
            'subject_id': view['subject']['id'], 'approval_id': approval['value']['id']}
        return command, self.checked('emails.export', {'payload': command}, label)

    def download(self, view, label='a'):
        return self.call('emails.download', {'request_id': 'export', 'subject_id': view['subject']['id']}, label)

    def counts(self):
        database = getattr(self, 'db', None) or self.database
        with database.connect() as connection:
            return {table: connection.execute('SELECT count(*) FROM ' + table).fetchone()[0]
                for table in ('preparation_contexts', 'intake_requests', 'review_commands', 'model_calls', 'runs')}

    def journey(self, label='a'):
        source, view = self.prepare(label)
        self.assertEqual(self.download(view, label)[0], 404)
        approval = self.approve(view, label)
        command, receipt = self.export(view, approval, label)
        status, download = self.download(view, label)
        self.assertEqual(status, 200, download)
        self.assertEqual(hashlib.sha256(download['content'].encode()).hexdigest(), receipt['value']['content_sha256'])
        self.assertEqual(download['content_sha256'], receipt['value']['content_sha256'])
        content = json.loads(download['content'])
        self.assertEqual(content['emails'], view['batch']['content']['rows'])
        self.assertEqual(content['live_send_authority'], 'none')
        self.assertEqual(self.checked('emails.receipt', {'operation': 'export', 'request_id': 'export'}, label)['observation'], 'historical_receipt')
        self.assertEqual(self.checked('emails.export', {'payload': command}, label), receipt)
        self.assertEqual(self.counts()['model_calls'], 0)
        self.assertEqual(self.counts()['runs'], 0)
        return source, view, approval, command, receipt, download


    @contextmanager
    def delayed_commit(self, seconds):
        native = self.apps['a'].application.applications
        observed = []
        if hasattr(self, 'wire'):
            original = native.database.send
            def delay(payload):
                if any(step['stmt']['sql'] == 'COMMIT' for request in payload['requests']
                        for step in request.get('batch', {}).get('steps', [])):
                    observed.append(True)
                    time.sleep(seconds)
                return original(payload)
            with patch.object(native.database, 'send', delay):
                yield observed
        else:
            original = native.guard_commit
            def delay(connection, window):
                original(connection, window)
                observed.append(True)
                time.sleep(seconds)
            with patch.object(native, 'guard_commit', delay):
                yield observed

    def expiry_case(self, view, operation, key):
        approval = self.approve(view, key='approve-' + key + '-' + operation.rsplit('.', 1)[1], ttl=1)
        if operation == 'emails.download':
            self.export(view, approval)
            return {'request_id': 'export', 'subject_id': view['subject']['id']}
        return {'payload': {'request_id': key, 'preparation_request_id': 'email',
            'subject_id': view['subject']['id'], 'approval_id': approval['value']['id']}}

    def assert_expired_result(self, operation, arguments, status, failure, before):
        self.assertIn(status, (409, 503), failure)
        self.assertNotIn('content', failure)
        self.assertEqual(failure['recovery'], 'reconcile_original_request')
        self.assertEqual(self.counts(), before)
        if operation == 'emails.export':
            self.assertEqual(self.call('emails.receipt', {'operation': 'export',
                'request_id': arguments['payload']['request_id']})[0], 404)
        else:
            historical = self.checked('emails.receipt', {'operation': 'export', 'request_id': 'export'})
            self.assertEqual(historical['observation'], 'historical_receipt')
            self.assertNotIn('content', historical['value'])

    def test_native_approval_expiry_survives_a_delayed_allowed_commit_decision(self):
        self.provision_roles()
        _, view = self.prepare()
        for operation in ('emails.export', 'emails.download'):
            with self.subTest(operation=operation):
                arguments = self.expiry_case(view, operation, 'late-export')
                before = self.counts()
                commit_decision = self.peer.decisions + 2
                delays = []
                def delay(path, count):
                    if path.endswith('/decisions') and count == commit_decision:
                        delays.append(True)
                        time.sleep(1.35)
                self.peer.before_reply = delay
                status, failure = self.call(operation, arguments)
                self.peer.before_reply = None
                self.assertEqual(delays, [True])
                self.assert_expired_result(operation, arguments, status, failure, before)

    def test_native_approval_deadline_reaches_the_actual_commit_guard(self):
        self.provision_roles()
        _, view = self.prepare()
        for operation in ('emails.export', 'emails.download'):
            with self.subTest(operation=operation):
                arguments = self.expiry_case(view, operation, 'delayed-commit-export')
                before = self.counts()
                with self.delayed_commit(1.35) as observed:
                    status, failure = self.call(operation, arguments)
                self.assertEqual(observed, [True])
                self.assert_expired_result(operation, arguments, status, failure, before)

    def test_native_approval_expiry_withholds_content_after_a_delayed_final_allow(self):
        self.provision_roles()
        _, view = self.prepare()
        arguments = self.expiry_case(view, 'emails.download', 'late-return')
        before = self.counts()
        return_decision = self.peer.decisions + 3
        delays = []
        def delay(path, count):
            if path.endswith('/decisions') and count == return_decision:
                delays.append(True)
                time.sleep(1.35)
        self.peer.before_reply = delay
        status, failure = self.call('emails.download', arguments)
        self.peer.before_reply = None
        self.assertEqual(delays, [True])
        self.assert_expired_result('emails.download', arguments, status, failure, before)


class TesterPreparationTests(PreparationJourney, unittest.TestCase):
    setUp = local.TesterAccessTests.setUp
    call = local.TesterAccessTests.call

    def compose(self, label):
        return build_tester_access(self.path, self.scopes[label], endpoint=self.peer.endpoint,
            control_credential=lambda: 'service-' + label, origin='https://tester.example.test',
            environment='test', preparation_access=True)

    def test_exact_preparation_review_export_and_restart_remain_organization_scoped(self):
        self.provision_roles()
        first = self.journey('a')
        second = self.journey('b')
        self.assertNotEqual(first[1]['batch']['id'], second[1]['batch']['id'])
        self.assertNotIn('Aster', second[5]['content'])
        # Reusing valid request names across organizations never selects another batch.
        self.assertEqual(self.download(first[1], 'b')[0], 409)
        self.apps['a'] = self.compose('a')
        self.assertEqual(self.download(first[1]), (200, first[5]))
        self.assertEqual(self.checked('emails.view', {'request_id': 'email'})['batch'], first[1]['batch'])
        self.assertEqual(self.counts()['review_commands'], 4)
        # A new Python process must reauthenticate and reconstruct the exact export.
        program = """import asyncio,json,sys
from acquisition.bootstrap import build_tester_access
from acquisition.adapters.gateplane import TesterBinding
from test_tester_access import asgi_request
app=build_tester_access(sys.argv[1],TesterBinding(**json.loads(sys.argv[2])),endpoint=sys.argv[3],control_credential=lambda:'service-a',origin='https://tester.example.test',environment='test',preparation_access=True)
status,value=asyncio.run(asgi_request(app,'human-a','emails.download',{'request_id':'export','subject_id':sys.argv[4]}))
print(json.dumps({'status':status,'value':value}))"""
        child = subprocess.run([sys.executable, '-c', program, str(self.path),
            json.dumps(asdict(self.scopes['a'])), self.peer.endpoint, first[1]['subject']['id']],
            env=os.environ | {'PYTHONPATH': 'src:tests'}, capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(json.loads(child.stdout), {'status': 200, 'value': first[5]})

    def test_new_preparation_permissions_are_opt_in_and_model_dispatch_stays_closed(self):
        old = local.TesterAccessTests.compose(self, 'a')
        self.peer.calls.clear()
        self.assertEqual(asyncio.run(local.asgi_request(old, 'human-a', 'contexts.preview', {}))[0], 403)
        for operation in ('emails.generate', 'email-generations.resume', 'models.connect', 'conversations.resume', 'emails.send'):
            self.assertEqual(self.call(operation, {})[0], 403)
        self.assertEqual(self.peer.calls, [])
        self.assertEqual(self.counts(), dict.fromkeys(self.counts(), 0))

    def test_current_capability_and_native_reviewer_role_are_both_required(self):
        self.provision_roles()
        _, view = self.prepare()
        command = {'request_id': 'approve', 'preparation_request_id': 'email',
            'subject_id': view['subject']['id'], 'decision': 'approve', 'reason': 'Exact review.', 'ttl_seconds': 60}
        self.peer.capabilities = {'human-a': {'acquisition:intake.read.v1'}}
        self.assertEqual(self.call('emails.decision', {'payload': command})[0], 403)
        self.peer.capabilities = {}
        self.assertEqual(self.call('emails.decision', {'payload': command})[0], 400)
        self.assertEqual(self.counts()['review_commands'], 0)
        approval = self.approve(view)
        self.export(view, approval)
        self.peer.capabilities = {'human-a': {'acquisition:preparation.read.v1'}}
        self.assertEqual(self.download(view)[0], 403)
        self.assertEqual(self.checked('emails.view', {'request_id': 'email'})['batch'], view['batch'])
        self.peer.capabilities = {}
        with self.db.transaction() as connection:
            connection.execute('DELETE FROM review_actors WHERE organization=?', (self.scopes['a'].organization,))
        before = self.counts()
        self.assertEqual(self.download(view)[0], 400)
        self.assertEqual(self.counts(), before)
        with self.db.connect() as connection:
            self.assertEqual(connection.execute('SELECT count(*) FROM review_actors WHERE organization=?', (self.scopes['a'].organization,)).fetchone()[0], 0)

    def test_preparation_writes_recheck_authority_after_rows_are_staged(self):
        self.provision_roles()
        _, brief, confirmation, email = self.source()
        preview = self.checked('contexts.preview', {'brief_id': brief['id'], 'brief_revision': 1})
        confirmation = confirmation | {'request_id': 'next-review', 'preview_id': preview['id'],
            'expected_context_revision': preview['context_revision']}
        before = self.counts()
        staged = []
        original = SqlitePreparationContexts._view
        def revoke_context(db, *args, **kwargs):
            value = original(db, *args, **kwargs)
            staged.append(db.execute('SELECT count(*) FROM preparation_contexts').fetchone()[0])
            self.peer.denied = True
            return value
        with patch.object(SqlitePreparationContexts, '_view', side_effect=revoke_context):
            self.assertEqual(self.call('contexts.confirm', {'payload': confirmation})[0], 403)
        self.assertEqual(staged, [before['preparation_contexts'] + 1])
        self.assertEqual(self.counts(), before)
        self.peer.denied = False
        original_view = SqliteIntakeEmails.view
        def revoke_email(store, db, *args, **kwargs):
            value = original_view(store, db, *args, **kwargs)
            staged.append(db.execute('SELECT count(*) FROM intake_requests').fetchone()[0])
            self.peer.denied = True
            return value
        with patch.object(SqliteIntakeEmails, 'view', autospec=True, side_effect=revoke_email):
            self.assertEqual(self.call('emails.prepare', {'payload': email})[0], 403)
        self.assertGreater(staged[-1], before['intake_requests'])
        self.assertEqual(self.counts(), before)

    def test_revocation_after_native_staging_rolls_back_decision_and_export(self):
        self.provision_roles()
        _, view = self.prepare()
        original = SqliteIntakeEmailReviews.command
        def revoke(store, *args):
            result = original(store, *args)
            self.peer.denied = True
            return result
        before = self.counts()
        with patch.object(SqliteIntakeEmailReviews, 'command', revoke):
            status, _ = self.call('emails.decision', {'payload': {'request_id': 'approve',
                'preparation_request_id': 'email', 'subject_id': view['subject']['id'],
                'decision': 'approve', 'reason': 'Reviewed the exact complete synthetic batch.', 'ttl_seconds': 3600}}, token='reviewer-a')
        self.assertEqual(status, 403)
        self.assertEqual(self.counts(), before)
        self.peer.denied = False
        approval = self.approve(view)
        before = self.counts()
        with patch.object(SqliteIntakeEmailReviews, 'command', revoke):
            status, _ = self.call('emails.export', {'payload': {'request_id': 'export',
                'preparation_request_id': 'email', 'subject_id': view['subject']['id'], 'approval_id': approval['value']['id']}})
        self.assertEqual(status, 403)
        self.assertEqual(self.counts(), before)

    def test_source_changes_block_the_cached_exact_export(self):
        self.provision_roles()
        source, view, _, _, _, _ = self.journey()
        company = source[0]
        changed = copy.deepcopy(company['draft'])
        changed['description'] = 'A revised company assertion.'
        self.checked('companies.save', {'payload': {'request_id': 'edit-company',
            'id': company['id'], 'expected_revision': 1, 'draft': changed}})
        self.assertEqual(self.download(view)[0], 409)
        current = self.checked('emails.view', {'request_id': 'email'})
        self.assertFalse(current['approval_valid'])
        self.assertFalse(current['review_ready'])
        self.assertEqual(current['batch'], view['batch'])

    def test_fresh_authority_at_return_withholds_private_content(self):
        self.provision_roles()
        self.prepare()
        for field, status in (('denied', 403), ('unavailable', 503)):
            with self.subTest(failure=field):
                before = self.counts()
                first = self.peer.decisions + 1
                def withdraw(path, count):
                    if path.endswith('/decisions') and count == first:
                        setattr(self.peer, field, True)
                self.peer.before_reply = withdraw
                code, failure = self.call('emails.view', {'request_id': 'email'})
                self.assertEqual(code, status, failure)
                self.assertNotIn('batch', failure)
                self.assertNotIn('content', failure)
                self.assertEqual(self.counts(), before)
                setattr(self.peer, field, False)
                self.peer.before_reply = None

    def test_historical_receipt_never_authorizes_download_after_access_or_approval_revocation(self):
        self.provision_roles()
        _, view, approval, _, _, _ = self.journey()
        self.checked('emails.revoke', {'payload': {'request_id': 'revoke',
            'preparation_request_id': 'email', 'approval_id': approval['value']['id'],
            'reason': 'Withdraw this exact export approval.'}}, token='reviewer-a')
        self.assertEqual(self.download(view)[0], 409)
        self.assertEqual(self.checked('emails.receipt', {'operation': 'export', 'request_id': 'export'})['observation'], 'historical_receipt')
        self.peer.denied = True
        self.assertEqual(self.download(view)[0], 403)
        self.assertEqual(self.call('emails.receipt', {'operation': 'export', 'request_id': 'export'})[0], 403)


class RemotePreparationTests(PreparationJourney, unittest.TestCase):
    setUp = remote.RemoteTesterAccessTests.setUp
    transport = remote.RemoteTesterAccessTests.transport

    def compose(self, label='a', **options):
        with self.transport():
            return build_tester_access(None, self.bindings[label], endpoint=self.peer.endpoint,
                control_credential=lambda: 'service-' + label, origin='https://tester.example.test',
                environment='test', remote_storage=self.settings, preparation_access=True, **options)

    def call(self, operation, arguments, label='a', token=None, **options):
        return asyncio.run(local.asgi_request(self.apps[label], token or 'human-' + label, operation, arguments, **options))

    def test_remote_exact_journey_fresh_instance_and_foreign_subject(self):
        self.provision_roles()
        first = self.journey('a')
        second = self.journey('b')
        self.assertNotEqual(first[1]['batch']['id'], second[1]['batch']['id'])
        self.assertEqual(self.download(first[1], 'b')[0], 409)
        self.apps['a'] = self.compose()
        self.assertEqual(self.download(first[1]), (200, first[5]))

    def test_lost_export_commit_ack_reconciles_original_key_without_duplicate_authority(self):
        self.provision_roles()
        _, view = self.prepare()
        approval = self.approve(view)
        original = self.database.send
        commits = []
        def lose(payload):
            result = original(payload)
            if any(step['stmt']['sql'] == 'COMMIT' for request in payload['requests'] for step in request.get('batch', {}).get('steps', [])):
                commits.append(payload)
                raise OSError('Lost fixture commit reply')
            return result
        self.apps['a'].application.applications.database.send = lose
        command = {'request_id': 'export', 'preparation_request_id': 'email',
            'subject_id': view['subject']['id'], 'approval_id': approval['value']['id']}
        self.assertEqual(self.call('emails.export', {'payload': command})[0], 503)
        self.assertEqual(len(commits), 1)
        self.assertEqual(self.counts()['review_commands'], 2)
        self.apps['a'] = self.compose()
        receipt = self.checked('emails.receipt', {'operation': 'export', 'request_id': 'export'})
        self.assertEqual(receipt['observation'], 'historical_receipt')
        self.checked('emails.export', {'payload': command})
        self.assertEqual(self.counts()['review_commands'], 2)
        self.assertEqual(self.download(view)[0], 200)

    def test_revocation_after_staged_remote_decision_rolls_back_its_receipt(self):
        self.provision_roles()
        _, view = self.prepare()
        original = SqliteIntakeEmailReviews.command
        before = self.counts()
        def revoke(store, *args):
            result = original(store, *args)
            self.peer.denied = True
            return result
        with patch.object(SqliteIntakeEmailReviews, 'command', revoke):
            status, _ = self.call('emails.decision', {'payload': {'request_id': 'approve',
                'preparation_request_id': 'email', 'subject_id': view['subject']['id'],
                'decision': 'approve', 'reason': 'Exact remote review.', 'ttl_seconds': 60}}, token='reviewer-a')
        self.assertEqual(status, 403)
        self.assertEqual(self.counts(), before)


class NativeDeadlineTests(unittest.TestCase):
    def test_clock_rollback_or_later_restriction_cannot_renew_native_time(self):
        clocks = [1000.0, 10.0]
        calls = []
        def authorize():
            calls.append(True)
            return AccessWindow(1005.0, 15.0, lambda: clocks[0], lambda: clocks[1])
        check = AccessCheck(authorize, lambda: clocks[0], lambda: clocks[1])
        check.restrict(1001.0)
        clocks[:] = [999.0, 10.5]
        check.restrict(1002.0)
        check()()
        clocks[:] = [999.5, 11.01]
        with self.assertRaises(AccessUnavailable):
            check()
        self.assertEqual(calls, [True])
