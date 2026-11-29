"""State, authority and recovery of native fake-provider YouTube task measurement."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from acquisition.bootstrap import build, build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.youtube_decision_inputs import BundledDecisionInputs
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider, WavDemoVerifier
from acquisition.youtube import YouTubeScope, YouTubeError, DAY_MS, WINDOW_MS, GRACE_MS
from acquisition.contracts import NotFound, canonical


class YouTubeMeasurementTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.path = Path(self.temp) / 'app.sqlite'
        self.day = (1795827600000 // DAY_MS) * DAY_MS
        self.now = [self.day / 1000 + 3600]
        self.clock = lambda: self.now[0]
        self.authority = LocalYouTubeAuthority('A')
        self.provider = FakeDemoTaskProvider(self.clock)
        self.native = build(self.path, clock=self.clock)
        self.youtube = build_youtube(self.path, self.clock, organization='A', authority=self.authority)
        conversation = self.native.conversations.create('A', 'youtube', 'Voice campaign')['id']
        self.youtube.message({'request_id': 'draft', 'conversation_id': conversation, 'expected_revision': 0,
                              'content': 'Prepare YouTube placements for video editors', 'draft_permission': 'placements'})
        self.campaign_id = self.youtube.campaigns.interactions(conversation)[-1]['campaign_id']
        self.app = self.open()
        source = BundledDecisionInputs(Path('.')).load(self.youtube.campaigns.scope)
        self.creative = source['manifest']['creatives'][0]['version']
        self.link_command = {'request_id': 'link', 'campaign_id': self.campaign_id, 'expected_revision': 1,
                             'placement_id': 'SAMPLE00001', 'creative_version': self.creative}

    def open(self, provider=None, *, read_only=False):
        campaigns = build_youtube(self.path, self.clock, organization='A', authority=self.authority,
                                  read_only=read_only).campaigns
        return build_youtube_measurement(campaigns, provider=provider or self.provider)

    def link(self, key='link'):
        return self.app.create_link(self.link_command | {'request_id': key})

    def arrive(self, link=None, key='arrival'):
        link = link or self.link()
        return self.app.arrive({'request_id': key, 'link_id': link['id'], 'visit_id': key})

    def sample(self, assignment, key='sample', text='A short fictional voice demo.'):
        return self.app.request_sample({'request_id': key, 'assignment_id': assignment['id'], 'text': text})

    def mature(self):
        self.now[0] = (self.day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000

    def snapshot(self, link, key='snapshot', supersedes=None):
        return self.app.snapshot({'request_id': key, 'link_id': link['id'], 'day_start_ms': self.day,
                                  'supersedes': supersedes})

    def rows(self):
        with self.youtube.campaigns.store.database.connect() as db:
            return [tuple(row) for row in db.execute('SELECT * FROM youtube_requests ORDER BY rowid')]

    def counts(self):
        with self.youtube.campaigns.store.database.connect() as db:
            return {t: db.execute('SELECT count(*) FROM ' + t).fetchone()[0] for t in
                    ('drafts', 'review_decisions', 'learning_outcomes', 'learning_beliefs', 'model_calls',
                     'youtube_revisions', 'youtube_approvals')}

    def test_requested_verified_output_retains_lineage_and_reopens_without_effects(self):
        before = self.counts()
        link = self.link()
        assignment = self.arrive(link)
        job = self.sample(assignment, text='Private authored input never in the journal.')
        result = job['observations'][0]
        self.assertEqual(result['status'], 'succeeded')
        self.assertEqual(result['output']['duration_ms'], 1000)
        self.assertEqual(result['output']['sha256'], hashlib.sha256(self.provider.wav()).hexdigest())
        b = job['binding']
        self.assertEqual((b['campaign_id'], b['brief_revision'], b['placement_id'], b['creative_version']),
                         (self.campaign_id, 1, 'SAMPLE00001', self.creative))
        self.assertEqual(b['reward_version'], 'qualified-demo-activation/v1')
        for name in ('asset_digest', 'context_fingerprint', 'candidate_snapshot_id', 'review_subject', 'decision_id'):
            self.assertTrue(b[name], name)
        self.assertEqual(assignment['source'], 'rehearsal')
        self.assertFalse(link['participant_collection'])
        self.assertIsNone(link['public_url'])
        self.assertNotIn('Private authored input', canonical(self.rows()))
        reopened = self.open(FakeDemoTaskProvider(self.clock))
        self.assertEqual(reopened.read('job', job['id']), job)
        replay = reopened.request_sample({'request_id': 'sample', 'assignment_id': assignment['id'],
                                         'text': 'Private authored input never in the journal.'})
        self.assertEqual(replay, job)
        self.assertEqual(reopened.provider.calls, [])
        self.assertEqual(before, self.counts())
        self.mature()
        snapshot = self.snapshot(link)
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual(snapshot['rehearsal_rate'], 1.0)
        self.assertEqual(snapshot['participant_support'], 0)
        for name in ('participant_rate', 'posterior_update', 'acquisition_efficiency'):
            self.assertIsNone(snapshot[name])
        self.assertEqual(before, self.counts())

    def test_visit_and_job_semantic_deduplication_survive_new_request_keys(self):
        link = self.link()
        first = self.arrive(link)
        duplicate = self.app.arrive({'request_id': 'another-key', 'link_id': link['id'], 'visit_id': 'arrival'})
        self.assertEqual(first, duplicate)
        job = self.sample(first)
        self.assertEqual(self.sample(first, key='another-job-key'), job)
        self.app.reconcile(job['id'])
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.app.read('job', job['id'])['observations']), 1)
        before = self.rows()
        with self.assertRaises(YouTubeError):
            self.sample(first, key='third-key', text='Different task input')
        with self.assertRaises(YouTubeError):
            self.sample(first, text='Different task input')
        self.assertEqual(before, self.rows())

    def test_mature_unknown_never_becomes_a_zero_or_observed_only_rate(self):
        link = self.link()
        good = self.arrive(link)
        pending = self.arrive(link, key='pending')
        no_request = self.arrive(link, key='no-request')
        self.sample(good)
        with patch.object(self.provider, 'submit', side_effect=TimeoutError('secret provider error')):
            job = self.sample(pending, key='pending-job')
        self.assertEqual(job['observations'][0]['status'], 'unknown')
        self.mature()
        snapshot = self.snapshot(link)
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 1, 'U': 1, 'N': 3})
        self.assertIsNone(snapshot['rehearsal_rate'])
        self.assertFalse(snapshot['coverage_complete'])
        self.assertEqual(snapshot['missing_outcome_bounds'], [1/3, 2/3])
        self.assertNotIn('secret provider error', canonical(self.rows()))
        self.assertEqual({r['assignment_id'] for r in snapshot['evidence']},
                         {good['id'], pending['id'], no_request['id']})

    def test_all_links_in_same_cell_day_enter_one_manifest(self):
        first, second = self.link(), self.link('second-link')
        self.assertEqual(first['binding'], second['binding'])
        self.sample(self.arrive(first))
        pending = self.arrive(second, key='second-arrival')
        with patch.object(self.provider, 'submit', side_effect=TimeoutError):
            self.sample(pending, key='uncertain')
        self.mature()
        snapshot = self.snapshot(first)
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})
        self.assertEqual(snapshot['missing_outcome_bounds'], [0.5, 1.0])
        with self.assertRaises(YouTubeError):
            self.snapshot(second, key='cannot-select-another-link')
        self.assertIsNone(snapshot['rehearsal_rate'])

    def test_receipt_recovery_uses_observation_only_and_requires_explicit_snapshot_correction(self):
        link, assignment = self.link(), self.arrive()
        original = self.provider.submit
        def accepted_then_lost(job, text):
            original(job, text)
            raise TimeoutError('acknowledgement lost')
        with patch.object(self.provider, 'submit', side_effect=accepted_then_lost):
            job = self.sample(assignment)
        self.mature()
        old = self.snapshot(link)
        self.assertEqual(old['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
        reopened = self.open()
        recovered = reopened.reconcile(job['id'])
        self.assertEqual(recovered['observations'][-1]['status'], 'succeeded')
        self.assertEqual(self.provider.calls, [job['id']])
        self.assertEqual(reopened.read('snapshot', old['id']), old)
        self.assertEqual(self.snapshot(link), old)
        with self.assertRaises(YouTubeError):
            self.snapshot(link, key='implicit-correction')
        new = self.snapshot(link, key='corrected', supersedes=old['id'])
        self.assertEqual(new['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual(new['supersedes'], old['id'])
        with self.assertRaises(YouTubeError):
            self.snapshot(link, key='empty-correction', supersedes=new['id'])
        self.assertEqual(reopened.read('snapshot', old['id']), old)

    def test_request_and_occurrence_windows_use_server_time_and_whole_day_maturity(self):
        link = self.link()
        assignment = self.arrive(link)
        self.now[0] += WINDOW_MS / 1000 + 0.001
        with self.assertRaises(YouTubeError):
            self.sample(assignment)
        self.assertEqual(self.provider.calls, [])
        self.now[0] = (self.day + DAY_MS + WINDOW_MS + GRACE_MS - 1) / 1000
        with self.assertRaises(YouTubeError):
            self.snapshot(link)
        self.mature()
        snapshot = self.snapshot(link)
        self.assertEqual(snapshot['counts'], {'S': 0, 'F': 1, 'U': 0, 'N': 1})

    def test_unverified_wav_stays_unknown_and_a_complete_provider_read_can_resolve_it(self):
        link, assignment = self.link(), self.arrive()
        original = self.provider.submit
        def invalid(job, text):
            result = original(job, text)
            return result | {'content': b'not playable'}
        with patch.object(self.provider, 'submit', side_effect=invalid):
            job = self.sample(assignment)
        self.assertEqual(job['observations'][0]['status'], 'unknown')
        self.assertEqual(job['observations'][0]['reason_code'], 'output_unverified')
        self.assertIsNone(job['observations'][0]['output'])
        self.mature()
        first = self.snapshot(link)
        self.assertEqual(first['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
        self.assertEqual(self.app.reconcile(job['id'])['execution_status'], 'succeeded')
        correction = self.snapshot(link, key='verified-output', supersedes=first['id'])
        self.assertEqual(correction['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(self.app.read('snapshot', first['id']), first)
        for value in (b'', self.provider.wav()[:-1], b'RIFF' + b'x' * 100, 'not bytes'):
            with self.subTest(value_type=type(value)):
                with self.assertRaises(ValueError):
                    WavDemoVerifier().verify(value)

    def test_foreign_scope_and_revoked_actor_cannot_inspect_or_contact_provider(self):
        link, assignment = self.link(), self.arrive()
        job = self.sample(assignment)
        before = self.rows()
        for scope in (YouTubeScope('foreign'), YouTubeScope('A', 'another-profile')):
            self.app.scope = scope
            for kind, value in (('link', link['id']), ('assignment', assignment['id']), ('job', job['id'])):
                with self.assertRaises((PermissionError, NotFound)):
                    self.app.read(kind, value)
            with self.assertRaises((PermissionError, NotFound)):
                self.app.reconcile(job['id'])
        self.app.scope = self.youtube.campaigns.scope
        self.authority.enabled = False
        with self.assertRaises(PermissionError):
            self.app.reconcile(job['id'])
        self.assertEqual(self.provider.reads, [])
        self.assertEqual(before, self.rows())

    def test_unexpired_link_rechecks_campaign_revision_assets_revocation_and_generation(self):
        link = self.link()
        view = self.youtube.campaigns.read(self.campaign_id)
        self.youtube.campaigns.command('save', {'request_id': 'edit', 'campaign_id': self.campaign_id,
            'expected_revision': 1, 'draft': view['campaign']['draft'] | {'title': 'A new brief revision'}})
        before = self.rows()
        with self.assertRaises(YouTubeError):
            self.arrive(link)
        self.assertEqual(before, self.rows())
        current = self.app.create_link(self.link_command | {'request_id': 'current', 'expected_revision': 2})
        assignment = self.arrive(current)
        self.app.revoke_link({'request_id': 'stop', 'link_id': current['id']})
        with self.assertRaises(YouTubeError):
            self.sample(assignment)
        self.assertEqual(self.provider.calls, [])

    def test_authority_change_during_final_check_rolls_back_creation(self):
        source = self.app.store.source
        original = source.load
        n = [0]
        def changed(scope):
            result = original(scope)
            n[0] += 1
            if n[0] == 2:
                self.authority.generation += 1
            return result
        before = self.rows()
        with patch.object(source, 'load', side_effect=changed):
            with self.assertRaises(YouTubeError):
                self.link()
        self.assertEqual(before, self.rows())
        self.assertEqual(self.provider.calls, [])

    def test_failed_write_rolls_back_job_and_retry_dispatches_once(self):
        assignment = self.arrive()
        original = self.app.store.put
        before = self.rows()
        def fail(db, scope, kind, value, payload, **kwargs):
            if kind == 'assignment-job':
                raise OSError('injected local write failure')
            return original(db, scope, kind, value, payload, **kwargs)
        with patch.object(self.app.store, 'put', side_effect=fail):
            with self.assertRaises(OSError):
                self.sample(assignment)
        self.assertEqual(before, self.rows())
        self.assertEqual(self.provider.calls, [])
        self.sample(assignment)
        self.assertEqual(len(self.provider.calls), 1)

    def test_concurrent_request_keys_cannot_dispatch_two_jobs_for_one_assignment(self):
        assignment = self.arrive()
        def request(key):
            return self.open().request_sample({'request_id': key, 'assignment_id': assignment['id'], 'text': 'Same input'})
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(request, ('one', 'two')))
        self.assertEqual(results[0]['id'], results[1]['id'])
        self.assertEqual(len(self.provider.calls), 1)
        self.assertEqual(len(self.app.read('job', results[0]['id'])['observations']), 1)

    def test_live_provider_descriptor_and_browser_attestations_are_rejected(self):
        before = self.rows()
        with patch.object(self.provider, 'descriptor', return_value={'mode': 'live', 'provider': 'paid', 'account': 'A'}):
            with self.assertRaises(YouTubeError):
                self.open()
        for extra in ({'source': 'participant'}, {'organization': 'foreign'}, {'verified': True}):
            with self.assertRaises(ValueError):
                self.app.create_link(self.link_command | extra)
        for revision in (True, 0, 2):
            with self.assertRaises(YouTubeError):
                self.app.create_link(self.link_command | {'expected_revision': revision})
        self.assertEqual(before, self.rows())
        self.assertEqual(self.provider.calls, [])

    def test_provider_job_receipt_identity_and_time_substitutions_leave_unknown_job(self):
        link = self.link()
        original = self.provider.submit
        changes = [{'job_id': 'another-job'}, {'occurred_at_ms': True},
                   {'occurred_at_ms': int(self.clock() * 1000) + 1}, {'status': 'made-up'}]
        for i, change in enumerate(changes):
            assignment = self.arrive(link, key='arrival-' + str(i))
            def invalid(job, text):
                return original(job, text) | change
            with patch.object(self.provider, 'submit', side_effect=invalid):
                with self.assertRaises((YouTubeError, ValueError)):
                    self.sample(assignment, key='request-' + str(i))
            # The native reservation fences another key, despite the malformed reply.
            self.sample(assignment, key='retry-' + str(i))
        self.assertEqual(len(self.provider.calls), len(changes))
        self.mature()
        self.assertEqual(self.snapshot(link)['counts'], {'S': 0, 'F': 0, 'U': 4, 'N': 4})

    def test_same_provider_receipt_cannot_support_two_assignments(self):
        link = self.link()
        first = self.sample(self.arrive(link))
        original = self.provider.submit
        receipt = first['observations'][0]['provider_receipt_id']
        second = self.arrive(link, key='second')
        def reused(job, text):
            return original(job, text) | {'receipt_id': receipt}
        with patch.object(self.provider, 'submit', side_effect=reused):
            with self.assertRaises(YouTubeError):
                self.sample(second, key='second-request')
        self.mature()
        self.assertEqual(self.snapshot(link)['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})

    def test_clock_rollback_cannot_add_an_assignment_to_a_frozen_day(self):
        link = self.link()
        self.arrive(link)
        self.mature()
        saved = self.snapshot(link)
        self.now[0] = self.day / 1000 + 7200
        with self.assertRaises(YouTubeError):
            self.arrive(link, key='backdated')
        self.assertEqual(self.app.read('snapshot', saved['id']), saved)
        self.assertEqual(len(saved['evidence']), 1)

    def test_read_only_reopen_preserves_receipts_and_fences_all_new_work(self):
        link, assignment = self.link(), self.arrive()
        job = self.sample(assignment)
        self.mature()
        snapshot = self.snapshot(link)
        before = self.rows()
        readonly = self.open(read_only=True)
        self.assertEqual(readonly.read('snapshot', snapshot['id']), snapshot)
        for operation in (lambda: readonly.create_link(self.link_command | {'request_id': 'new'}),
                          lambda: readonly.reconcile(job['id']),
                          lambda: readonly.arrive({'request_id': 'new', 'link_id': link['id'], 'visit_id': 'new'})):
            with self.assertRaises(YouTubeError):
                operation()
        self.assertEqual(before, self.rows())

    def test_terminal_result_conflict_cannot_rewrite_original_observation(self):
        assignment = self.arrive()
        job = self.sample(assignment)
        original = deepcopy(job)
        self.provider.results[job['id']] = self.provider.results[job['id']] | {
            'status': 'failed', 'content': None, 'receipt_id': 'different-terminal'}
        with self.assertRaises(YouTubeError):
            self.app.reconcile(job['id'])
        self.assertEqual(self.app.read('job', job['id']), original)

    def test_process_loss_after_provider_acceptance_recovers_without_another_submission(self):
        assignment = self.arrive()
        provider_dir = Path(self.temp) / 'provider'
        provider_dir.mkdir()
        command = {'request_id': 'crash-sample', 'assignment_id': assignment['id'], 'text': 'Private crash-test input'}
        code = """import json, os, sys
from pathlib import Path
from acquisition.bootstrap import build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider
clock = lambda: float(sys.argv[3])
provider = FakeDemoTaskProvider(clock, receipt_directory=Path(sys.argv[2]))
original = provider.submit
def crash(job, text):
    original(job, text)
    os._exit(73)
provider.submit = crash
campaigns = build_youtube(sys.argv[1], clock, organization='A', authority=LocalYouTubeAuthority('A')).campaigns
app = build_youtube_measurement(campaigns, provider=provider)
app.request_sample(json.loads(sys.argv[4]))
"""
        child = subprocess.run([sys.executable, '-c', code, str(self.path), str(provider_dir),
                                str(self.clock()), json.dumps(command)],
                               env=dict(os.environ, PYTHONPATH='src'), capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 73, child.stderr)
        provider = FakeDemoTaskProvider(self.clock, receipt_directory=provider_dir)
        reopened = self.open(provider)
        job = reopened.request_sample(command)
        self.assertEqual(job['execution_status'], 'unknown')
        self.assertFalse(job['can_resubmit'])
        recovered = reopened.reconcile(job['id'])
        self.assertEqual(recovered['execution_status'], 'succeeded')
        self.assertEqual(provider.calls, [])
        self.assertEqual(len(list(provider_dir.glob('*.json'))), 1)
        self.assertNotIn('Private crash-test input', canonical(self.rows()))
        self.assertNotIn('Private crash-test input', next(provider_dir.glob('*.json')).read_text())

    def test_reservation_without_dispatch_is_not_automatically_retried(self):
        assignment = self.arrive()
        with patch.object(self.app.store, 'before_dispatch', side_effect=OSError('stopped before dispatch')):
            with self.assertRaises(OSError):
                self.sample(assignment)
        job = self.sample(assignment)
        self.assertEqual(job['execution_status'], 'reserved')
        self.assertEqual(self.provider.calls, [])
        with self.assertRaises(YouTubeError):
            self.app.reconcile(job['id'])
        self.mature()
        result = self.snapshot(self.link())
        self.assertEqual(result['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})

    def test_changed_assets_and_expired_link_do_not_admit_new_assignments(self):
        link = self.link()
        source = self.app.store.source
        original = source.load
        from acquisition.contracts import digest
        def changed(scope):
            data = deepcopy(original(scope))
            data['manifest']['creatives'][0]['cost_per_batch_pence'] += 1
            m = data['manifest']
            m['id'] = 'candidate_snapshot_' + digest({k: v for k, v in m.items() if k != 'id'})
            return data
        before = self.rows()
        with patch.object(source, 'load', side_effect=changed):
            with self.assertRaises(YouTubeError):
                self.arrive(link)
        self.assertEqual(before, self.rows())
        self.now[0] = link['expires_at_ms'] / 1000
        with self.assertRaises(YouTubeError):
            self.arrive(link)
        self.assertEqual(before, self.rows())

    def test_late_occurrence_is_not_qualified_success_even_with_playable_output(self):
        link = self.link()
        assignment = self.arrive(link)
        original = self.provider.submit
        def slow(job, text):
            self.now[0] += WINDOW_MS / 1000 + 1
            return original(job, text)
        with patch.object(self.provider, 'submit', side_effect=slow):
            job = self.sample(assignment)
        self.assertEqual(job['execution_status'], 'succeeded')
        self.mature()
        self.assertEqual(self.snapshot(link)['counts'], {'S': 0, 'F': 1, 'U': 0, 'N': 1})

    def test_new_journal_rows_inherit_native_update_delete_and_replace_guards(self):
        import sqlite3
        self.arrive()
        before = self.rows()
        db = self.youtube.campaigns.store.database
        row = next(row for row in before if row[2] == 'youtube.measurement.record.v1')
        for sql, params in (
            ('UPDATE youtube_requests SET receipt=? WHERE organization=? AND actor=? AND operation=? AND request=?',
             ('{}', *row[:4])),
            ('DELETE FROM youtube_requests WHERE organization=? AND actor=? AND operation=? AND request=?', row[:4]),
            ('INSERT OR REPLACE INTO youtube_requests VALUES(?,?,?,?,?,?)', row)):
            with self.subTest(sql=sql):
                with self.assertRaises(sqlite3.IntegrityError):
                    with db.transaction() as connection:
                        connection.execute(sql, params)
        self.assertEqual(before, self.rows())

    def test_fresh_interpreter_inspects_exact_snapshot_without_calls_or_journal_writes(self):
        link, assignment = self.link(), self.arrive()
        self.sample(assignment)
        self.mature()
        saved = self.snapshot(link)
        before = self.rows()
        code = """import json, sys
from acquisition.bootstrap import build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
campaigns = build_youtube(sys.argv[1], lambda:float(sys.argv[2]), organization='A',
                          authority=LocalYouTubeAuthority('A'), read_only=True).campaigns
app = build_youtube_measurement(campaigns)
print(json.dumps({'snapshot':app.read('snapshot',sys.argv[3]),'calls':app.provider.calls}))
"""
        child = subprocess.run([sys.executable, '-c', code, str(self.path), str(self.clock()), saved['id']],
                               env=dict(os.environ, PYTHONPATH='src'), capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        self.assertEqual(json.loads(child.stdout), {'snapshot': saved, 'calls': []})
        self.assertEqual(before, self.rows())

    def test_authority_generation_does_not_split_a_frozen_cell_day(self):
        first = self.link()
        self.sample(self.arrive(first))
        self.authority.generation += 1
        second = self.link('new-authority-link')
        self.assertNotEqual(first['binding']['review_subject'], second['binding']['review_subject'])
        assignment = self.arrive(second, key='new-authority-arrival')
        with patch.object(self.provider, 'submit', side_effect=TimeoutError):
            self.sample(assignment, key='new-authority-request')
        self.mature()
        result = self.snapshot(second)
        self.assertEqual(result['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})
        self.assertIsNone(result['rehearsal_rate'])
        self.assertEqual(result['missing_outcome_bounds'], [0.5, 1.0])

    def test_revoked_or_readonly_recovery_is_denied_before_provider_observation(self):
        assignment = self.arrive()
        job = self.sample(assignment)
        readonly = self.open(read_only=True)
        with self.assertRaises(YouTubeError):
            readonly.reconcile(job['id'])
        self.assertEqual(self.provider.reads, [])
        self.authority.enabled = False
        with self.assertRaises(PermissionError):
            self.app.reconcile(job['id'])
        self.assertEqual(self.provider.reads, [])

    def test_authority_loss_after_effect_retains_provider_receipt_for_later_reconciliation(self):
        assignment = self.arrive()
        original = self.provider.submit
        def revoked_after_acceptance(job, text):
            result = original(job, text)
            self.authority.enabled = False
            return result
        with patch.object(self.provider, 'submit', side_effect=revoked_after_acceptance):
            with self.assertRaises(PermissionError):
                self.sample(assignment)
        self.authority.enabled = True
        job = self.sample(assignment)
        self.assertEqual(job['execution_status'], 'unknown')
        recovered = self.app.reconcile(job['id'])
        self.assertEqual(recovered['execution_status'], 'succeeded')
        self.assertEqual(len(self.provider.calls), 1)

    def test_late_ingestion_requires_a_correction_even_before_the_first_snapshot(self):
        link, assignment = self.link(), self.arrive()
        original = self.provider.submit
        def lost(job, text):
            original(job, text)
            raise TimeoutError
        with patch.object(self.provider, 'submit', side_effect=lost):
            job = self.sample(assignment)
        self.now[0] += (WINDOW_MS + GRACE_MS) / 1000 + 1
        self.app.reconcile(job['id'])
        self.mature()
        first = self.snapshot(link)
        self.assertEqual(first['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
        fixed = self.snapshot(link, key='late-correction', supersedes=first['id'])
        self.assertEqual(fixed['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual(self.app.read('snapshot', first['id']), first)

    def test_next_day_assignment_cannot_change_previous_day_denominator(self):
        link = self.link()
        first = self.arrive(link)
        self.sample(first)
        self.now[0] = self.day / 1000 + DAY_MS / 1000 + 1
        next_day = self.arrive(link, key='next-day')
        self.mature()
        saved = self.snapshot(link)
        self.assertEqual(saved['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual([e['assignment_id'] for e in saved['evidence']], [first['id']])
        self.assertNotIn(next_day['id'], canonical(saved['evidence']))

    def test_link_revoked_between_reservation_and_dispatch_causes_zero_submissions(self):
        link = self.link()
        assignment = self.arrive(link)
        original = self.app.store.before_dispatch
        def revoke(scope, actor, job_id):
            self.app.revoke_link({'request_id': 'revoke-at-dispatch', 'link_id': link['id']})
            return original(scope, actor, job_id)
        with patch.object(self.app.store, 'before_dispatch', side_effect=revoke):
            with self.assertRaises(YouTubeError):
                self.sample(assignment)
        self.assertEqual(self.provider.calls, [])

    def test_rehearsal_command_preserves_saved_snapshots_in_a_fresh_interpreter(self):
        root = Path(self.temp) / 'rehearsal'
        command = [sys.executable, '-m', 'scripts.rehearse_youtube_measurement', '--root', str(root)]
        child = subprocess.run(command, env=dict(os.environ, PYTHONPATH='src'), capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 0, child.stderr)
        result = json.loads(child.stdout)
        self.assertEqual(result['initial_counts'], {'S': 1, 'F': 1, 'U': 1, 'N': 3})
        self.assertEqual(result['corrected_counts'], {'S': 2, 'F': 1, 'U': 0, 'N': 3})
        self.assertIsNone(result['initial_rate'])
        self.assertEqual(result['recovery_submissions'], 0)
        self.assertTrue(result['fresh_process_equal'])
        self.assertEqual(result['participant_support'], 0)
        again = subprocess.run(command, env=dict(os.environ, PYTHONPATH='src'), capture_output=True, text=True, timeout=30)
        self.assertNotEqual(again.returncode, 0)
        self.assertIn('empty rehearsal root', again.stderr)
        self.assertEqual(json.loads((root / 'results.json').read_text()), result)

    def test_conclusive_provider_failure_is_a_known_negative_after_maturity(self):
        link, assignment = self.link(), self.arrive()
        original = self.provider.submit
        def failed(job, text):
            result = original(job, text) | {'receipt_id': 'failed-' + job['id'], 'status': 'failed', 'content': None}
            self.provider.results[job['id']] = result
            return result
        with patch.object(self.provider, 'submit', side_effect=failed):
            job = self.sample(assignment)
        self.assertEqual(job['execution_status'], 'failed')
        self.mature()
        self.assertEqual(self.snapshot(link)['counts'], {'S': 0, 'F': 1, 'U': 0, 'N': 1})

    def test_snapshot_persists_the_checked_clock_when_clock_regresses_before_storage(self):
        link = self.link()
        self.arrive(link)
        self.mature()
        cutoff = int(self.clock() * 1000)
        earlier = self.day / 1000 + 7200
        store = self.app.store
        finish, guard = store.finish, store.guard
        def fall_after_checked_read():
            values = iter((self.clock(), earlier))
            return lambda: next(values, earlier)
        def commit_with_clock_regression(*args, **kwargs):
            def checked_then_clock_falls(*guard_args, **guard_kwargs):
                generation = guard(*guard_args, **guard_kwargs)
                store.native.clock = fall_after_checked_read()
                return generation
            try:
                with patch.object(store, 'guard', side_effect=checked_then_clock_falls):
                    return finish(*args, **kwargs)
            finally:
                store.native.clock = self.clock
        with patch.object(store, 'finish', side_effect=commit_with_clock_regression):
            saved = self.snapshot(link)
        self.assertEqual(saved['cutoff_ms'], cutoff)
        with self.youtube.campaigns.store.database.connect() as db:
            record = db.execute("SELECT receipt FROM youtube_requests WHERE organization='A' "
                                "AND json_extract(receipt,'$.kind')='clock' ORDER BY rowid DESC LIMIT 1").fetchone()
            self.assertEqual(json.loads(record[0])['payload']['at_ms'], cutoff)
        before = self.rows()
        self.now[0] = earlier
        with self.assertRaisesRegex(YouTubeError, 'measurement clock regressed'):
            self.arrive(link, key='backdated-after-clock-fell-at-commit')
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.app.read('snapshot', saved['id']), saved)
        self.mature()
        with self.assertRaises(YouTubeError):
            self.snapshot(link, key='no-new-evidence', supersedes=saved['id'])

    def other_organization_measurement(self, organization='B'):
        authority = LocalYouTubeAuthority(organization)
        youtube = build_youtube(self.path, self.clock, organization=organization, authority=authority)
        conversation = self.native.conversations.create(organization, 'other-youtube', 'Other scoped brief')['id']
        youtube.message({'request_id': 'draft', 'conversation_id': conversation, 'expected_revision': 0,
                         'content': 'Prepare YouTube placements for video editors', 'draft_permission': 'placements'})
        campaign = youtube.campaigns.interactions(conversation)[-1]['campaign_id']
        provider = FakeDemoTaskProvider(self.clock)
        app = build_youtube_measurement(youtube.campaigns, provider=provider)
        link = app.create_link(self.link_command | {'campaign_id': campaign})
        assignment = app.arrive({'request_id': 'arrival', 'link_id': link['id'], 'visit_id': 'arrival'})
        return app, provider, link, assignment

    @staticmethod
    def shared_receipt_provider(provider):
        original = provider.submit
        def submit(job, text):
            result = original(job, text) | {'receipt_id': 'shared-account-receipt'}
            provider.results[job['id']] = result
            return result
        return submit

    def test_same_account_receipt_cannot_support_jobs_in_two_organizations(self):
        first_link = self.link()
        first_assignment = self.arrive(first_link)
        with patch.object(self.provider, 'submit', side_effect=self.shared_receipt_provider(self.provider)):
            first = self.sample(first_assignment)
        other, provider, link, assignment = self.other_organization_measurement()
        with patch.object(provider, 'submit', side_effect=self.shared_receipt_provider(provider)):
            with self.assertRaises(YouTubeError) as denied:
                other.request_sample({'request_id': 'sample', 'assignment_id': assignment['id'],
                                      'text': 'Another authored task'})
        self.assertEqual(denied.exception.code, 'measurement_provider_receipt_conflict')
        for private_id in (first['id'], first_assignment['id'], first_link['id']):
            self.assertNotIn(private_id, str(denied.exception))
        second = other.request_sample({'request_id': 'replay', 'assignment_id': assignment['id'],
                                       'text': 'Another authored task'})
        self.assertEqual(second['execution_status'], 'unknown')
        self.assertEqual(len(provider.calls), 1)
        legitimate = other.arrive({'request_id': 'legitimate-arrival', 'link_id': link['id'],
                                   'visit_id': 'legitimate-visit'})
        accepted = other.request_sample({'request_id': 'legitimate-sample', 'assignment_id': legitimate['id'],
                                        'text': 'Another genuine authored task receipt'})
        self.assertEqual(accepted['execution_status'], 'succeeded')
        self.assertEqual(len(provider.calls), 2)
        self.mature()
        self.assertEqual(self.snapshot(first_link)['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        snapshot = other.snapshot({'request_id': 'snapshot', 'link_id': link['id'],
                                  'day_start_ms': self.day, 'supersedes': None})
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})
        self.assertIsNone(snapshot['rehearsal_rate'])

    def test_competing_organizations_claim_one_account_receipt_atomically(self):
        first_link = self.link()
        first_assignment = self.arrive(first_link)
        other, provider, link, assignment = self.other_organization_measurement()
        cases = [(self.app, self.provider, first_link, first_assignment), (other, provider, link, assignment)]
        def submit(case):
            app, provider, link, assignment = case
            with patch.object(provider, 'submit', side_effect=self.shared_receipt_provider(provider)):
                try:
                    job = app.request_sample({'request_id': 'sample', 'assignment_id': assignment['id'], 'text': 'Task'})
                    return ('succeeded', job['id'])
                except YouTubeError as error:
                    return (error.code, None)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(submit, cases))
        self.assertEqual(sorted(status for status, _ in results),
                         ['measurement_provider_receipt_conflict', 'succeeded'])
        self.assertEqual(sum(len(p.calls) for _, p, _, _ in cases), 2)
        self.mature()
        snapshots = [app.snapshot({'request_id': 'snapshot', 'link_id': link['id'],
                                   'day_start_ms': self.day, 'supersedes': None})
                     for app, _, link, _ in cases]
        self.assertEqual(sum(s['counts']['S'] for s in snapshots), 1)
        self.assertEqual(sum(s['counts']['U'] for s in snapshots), 1)

    def test_legacy_cross_organization_collisions_block_new_certification_but_preserve_history(self):
        first_link = self.link()
        first_assignment = self.arrive(first_link)
        with patch.object(self.provider, 'submit', side_effect=self.shared_receipt_provider(self.provider)):
            first = self.sample(first_assignment)
        other, provider, link, assignment = self.other_organization_measurement()
        # Reconstruct the old organization-only writer without editing saved history.
        with patch.object(other.store, 'require_provider_receipt', return_value=False):
            with patch.object(provider, 'submit', side_effect=self.shared_receipt_provider(provider)):
                second = other.request_sample({'request_id': 'sample', 'assignment_id': assignment['id'], 'text': 'Task'})
        self.mature()
        with patch.object(self.app.store, 'require_provider_receipt', return_value=True):
            historical = self.snapshot(first_link)
        before = self.rows()
        for app, job in ((self.app, first), (other, second)):
            with self.assertRaises(YouTubeError) as denied:
                app.reconcile(job['id'])
            self.assertEqual(denied.exception.code, 'measurement_provider_receipt_conflict')
        with self.assertRaises(YouTubeError) as denied:
            self.snapshot(first_link, key='recertify', supersedes=historical['id'])
        self.assertEqual(denied.exception.code, 'measurement_provider_receipt_conflict')
        with self.assertRaises(YouTubeError) as denied:
            other.snapshot({'request_id': 'snapshot', 'link_id': link['id'],
                            'day_start_ms': self.day, 'supersedes': None})
        self.assertEqual(denied.exception.code, 'measurement_provider_receipt_conflict')
        self.assertEqual(self.app.read('snapshot', historical['id']), historical)
        self.assertEqual(self.rows(), before)

    def test_failed_observation_rolls_back_account_claim_without_blocking_another_organization(self):
        first_link = self.link()
        first_assignment = self.arrive(first_link)
        original = self.app.store.put
        def write_failure(db, scope, kind, key, value, **kwargs):
            if kind == 'result':
                raise OSError('Authored receipt write failure')
            return original(db, scope, kind, key, value, **kwargs)
        with patch.object(self.provider, 'submit', side_effect=self.shared_receipt_provider(self.provider)):
            with patch.object(self.app.store, 'put', side_effect=write_failure):
                with self.assertRaises(OSError):
                    self.sample(first_assignment)
        other, provider, link, assignment = self.other_organization_measurement()
        with patch.object(provider, 'submit', side_effect=self.shared_receipt_provider(provider)):
            accepted = other.request_sample({'request_id': 'sample', 'assignment_id': assignment['id'], 'text': 'Task'})
        self.assertEqual(accepted['execution_status'], 'succeeded')
        first = self.sample(first_assignment)
        self.assertEqual(first['execution_status'], 'unknown')
        with self.assertRaises(YouTubeError):
            self.app.reconcile(first['id'])
        self.assertEqual(len(self.provider.calls), 1)
        self.mature()
        self.assertEqual(self.snapshot(first_link)['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
        self.assertEqual(other.snapshot({'request_id': 'snapshot', 'link_id': link['id'],
                         'day_start_ms': self.day, 'supersedes': None})['counts'],
                         {'S': 1, 'F': 0, 'U': 0, 'N': 1})

    def test_saved_snapshot_cutoff_fences_a_clock_floor_corrupted_by_the_legacy_writer(self):
        link = self.link()
        self.arrive(link)
        self.mature()
        earlier = self.day / 1000 + 7200
        def legacy_finish(db, scope, actor, generation, floor, **kwargs):
            self.app.store.put(db, scope, 'clock', 'legacy-regressed-clock', {'at_ms': int(earlier * 1000)})
        with patch.object(self.app.store, 'finish', side_effect=legacy_finish):
            saved = self.snapshot(link)
        before = self.rows()
        self.now[0] = earlier
        with self.assertRaises(YouTubeError):
            self.arrive(link, key='backdated-after-upgrade')
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.app.read('snapshot', saved['id']), saved)

    def test_new_job_requires_initial_and_recovery_result_capacity_before_effect(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        for limit in (1, 2):
            with self.subTest(limit=limit):
                app, provider, link, first = self.other_organization_measurement('dispatch-capacity-' + str(limit))
                command = {'request_id': 'first', 'assignment_id': first['id'], 'text': 'First task'}
                saved = app.request_sample(command)
                second = app.arrive({'request_id': 'second', 'link_id': link['id'], 'visit_id': 'second'})
                before, calls = self.rows(), list(provider.calls)
                with patch.dict(RECORD_LIMITS, {'result': limit}):
                    with self.assertRaises(YouTubeError) as denied:
                        app.request_sample({'request_id': 'second', 'assignment_id': second['id'], 'text': 'Second task'})
                    self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
                    self.assertEqual(provider.calls, calls)
                    self.assertEqual(self.rows(), before)
                    self.assertEqual(app.request_sample(command), saved)
                    self.assertEqual(app.reconcile(saved['id']), saved)
                    self.assertEqual(self.rows(), before)

    def test_concurrent_inflight_job_reserves_both_observation_slots(self):
        from threading import Event
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        first, second = self.arrive(key='first'), self.arrive(key='second')
        started, release = Event(), Event()
        submit = self.provider.submit
        def delayed(job, text):
            if job['assignment_id'] == first['id']:
                started.set()
                if not release.wait(10):
                    raise TimeoutError('Authored delayed provider')
            return submit(job, text)
        with patch.dict(RECORD_LIMITS, {'result': 3}), patch.object(self.provider, 'submit', side_effect=delayed):
            with ThreadPoolExecutor(max_workers=2) as pool:
                future = pool.submit(self.sample, first, 'first')
                try:
                    self.assertTrue(started.wait(5))
                    before = self.rows()
                    denied = pool.submit(self.sample, second, 'second')
                    with self.assertRaises(YouTubeError) as failure:
                        denied.result(timeout=5)
                    self.assertEqual(failure.exception.code, 'measurement_capacity_exhausted')
                    self.assertEqual(self.rows(), before)
                finally:
                    release.set()
                saved = future.result(timeout=5)
            self.assertEqual(saved['execution_status'], 'succeeded')
            self.assertEqual(self.provider.calls, [saved['id']])
            self.assertEqual(self.open().reconcile(saved['id']), saved)
            second_job = self.sample(second, 'second')
            self.assertEqual(second_job['execution_status'], 'succeeded')
            self.assertEqual(self.provider.calls, [saved['id'], second_job['id']])

    def test_pending_jobs_keep_recovery_slots_across_restart_and_extra_unknowns(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        directory = Path(self.temp) / 'provider-receipts'
        provider = FakeDemoTaskProvider(self.clock, directory)
        self.app = self.open(provider)
        assignments = [self.arrive(key=key) for key in ('first', 'second', 'third')]
        submit = provider.submit
        def lost(job, text):
            submit(job, text)
            raise TimeoutError('Authored lost response after provider acceptance')
        with patch.dict(RECORD_LIMITS, {'result': 4}):
            with patch.object(provider, 'submit', side_effect=lost):
                jobs = [self.sample(a, key='sample-' + str(i)) for i, a in enumerate(assignments[:2])]
            self.assertEqual([j['execution_status'] for j in jobs], ['unknown', 'unknown'])
            before = self.rows()
            with self.assertRaises(YouTubeError) as denied:
                self.sample(assignments[2], key='third')
            self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
            extra = {'job_id': jobs[0]['id'], 'receipt_id': 'extra-pending-receipt', 'status': 'unknown',
                     'occurred_at_ms': jobs[0]['requested_at_ms'], 'content': None}
            with patch.object(provider, 'observe', return_value=extra):
                with self.assertRaises(YouTubeError) as denied:
                    self.app.reconcile(jobs[0]['id'])
            self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
            self.assertEqual(self.rows(), before)
            self.assertEqual(len(provider.calls), 2)
            code = """import json, sys
from acquisition.bootstrap import build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider
from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
RECORD_LIMITS['result'] = 4
clock = lambda:float(sys.argv[2])
campaigns = build_youtube(sys.argv[1], clock, organization='A', authority=LocalYouTubeAuthority('A')).campaigns
provider = FakeDemoTaskProvider(clock, sys.argv[3])
app = build_youtube_measurement(campaigns, provider=provider)
jobs = [app.reconcile(value) for value in sys.argv[4:]]
print(json.dumps({'jobs':jobs, 'calls':provider.calls}))
"""
            child = subprocess.run([sys.executable, '-c', code, str(self.path), str(self.clock()), str(directory),
                                    *[j['id'] for j in jobs]], env=dict(os.environ, PYTHONPATH='src'),
                                   capture_output=True, text=True, timeout=20)
            self.assertEqual(child.returncode, 0, child.stderr)
            recovered = json.loads(child.stdout)
            self.assertEqual(recovered['calls'], [])
            self.assertEqual([j['execution_status'] for j in recovered['jobs']], ['succeeded', 'succeeded'])
            self.assertEqual([len(j['observations']) for j in recovered['jobs']], [2, 2])
            for job in recovered['jobs']:
                self.assertEqual(self.app.read('job', job['id']), job)
            self.mature()
            self.assertEqual(self.snapshot(self.link())['counts'], {'S': 2, 'F': 1, 'U': 0, 'N': 3})

    def test_capacity_reservation_rolls_back_and_dispatch_rechecks_saved_work(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        from acquisition.contracts import digest
        assignment = self.arrive()
        command = {'request_id': 'sample', 'assignment_id': assignment['id'],
                   'input_sha256': digest({'task_version': 'generated-voice-sample/v1', 'text': 'A task'})}
        before = self.rows()
        with patch.dict(RECORD_LIMITS, {'result': 2}):
            with patch.object(self.app.store, 'finish', side_effect=OSError('Authored reservation write failure')):
                with self.assertRaises(OSError):
                    self.app.store.reserve(self.app.scope, self.app.actor, command, self.provider.descriptor())
            self.assertEqual(self.rows(), before)
            job, dispatch = self.app.store.reserve(self.app.scope, self.app.actor, command, self.provider.descriptor())
            self.assertTrue(dispatch)
            before = self.rows()
            with patch.dict(RECORD_LIMITS, {'result': 1}):
                with self.assertRaises(YouTubeError) as denied:
                    self.app.store.before_dispatch(self.app.scope, self.app.actor, job['id'])
                self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
            self.assertEqual(self.rows(), before)
            self.assertEqual(self.provider.calls, [])
            self.assertFalse(self.app.read('job', job['id'])['dispatch_recorded'])
            self.assertEqual(self.app.store.before_dispatch(self.app.scope, self.app.actor, job['id']), job)

    def seed_measurement_records(self, records):
        """Seed valid historical journal envelopes in one real SQLite transaction."""
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_ACTOR, RECORD_OP
        from acquisition.contracts import digest
        scope = self.app.scope
        values = []
        for kind, key, payload, account_key in records:
            request = kind + ':' + digest({'profile': None if account_key else scope.profile_id, 'value': key})
            record = {'schema': 'youtube-measurement-record/v1', 'organization': scope.organization,
                      'profile_id': scope.profile_id, 'kind': kind, 'key': request, 'payload': payload}
            values.append((scope.organization, RECORD_ACTOR, RECORD_OP, request, digest(record), canonical(record)))
        with self.app.store.database.transaction() as db:
            db.executemany('INSERT INTO youtube_requests VALUES(?,?,?,?,?,?)', values)

    def test_result_capacity_rejects_overflow_atomically_and_preserves_replays_and_reads(self):
        from acquisition.contracts import digest
        link = self.link()
        assignment = self.arrive(link)
        with patch.object(self.provider, 'submit', side_effect=TimeoutError):
            job = self.sample(assignment)
        initial = job['observations'][0]
        records = []
        owner = {'job_id': job['id'], 'assignment_id': assignment['id'], 'profile_id': self.app.scope.profile_id}
        for index in range(9999):
            stable = {k: v for k, v in initial.items() if k not in {'id', 'observed_at_ms'}}
            stable['provider_receipt_id'] = 'pending-' + str(index)
            value = stable | {'id': 'ytmr_' + digest(stable), 'observed_at_ms': initial['observed_at_ms']}
            records.append(('provider-receipt', [job['provider'], stable['provider_receipt_id']], owner, True))
            records.append(('result', value['id'], value, False))
        self.seed_measurement_records(records)
        before = self.rows()
        self.provider.results[job['id']] = {'job_id': job['id'], 'receipt_id': 'next-result-at-capacity',
            'status': 'succeeded', 'occurred_at_ms': job['requested_at_ms'], 'content': self.provider.wav()}
        with self.assertRaises(YouTubeError) as denied:
            self.app.reconcile(job['id'])
        self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
        self.assertEqual(self.rows(), before)
        readable = self.app.read('job', job['id'])
        self.assertEqual(len(readable['observations']), 10000)
        self.assertEqual(readable['execution_status'], 'unknown')
        self.provider.results[job['id']] = {'job_id': job['id'], 'receipt_id': initial['provider_receipt_id'],
            'status': 'unknown', 'occurred_at_ms': job['requested_at_ms'], 'content': None}
        self.assertEqual(self.app.reconcile(job['id']), readable)
        self.assertEqual(self.rows(), before)
        self.mature()
        snapshot = self.snapshot(link)
        self.assertEqual(snapshot['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
        self.assertIsNone(snapshot['rehearsal_rate'])
        other, _, _, other_assignment = self.other_organization_measurement('capacity-is-independent')
        self.assertEqual(other.request_sample({'request_id': 'sample', 'assignment_id': other_assignment['id'],
                                               'text': 'An independent authored task'})['execution_status'], 'succeeded')

    def test_scanned_record_kinds_reject_the_next_append_and_allow_replay_at_capacity(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        for kind in ('link', 'assignment', 'job', 'snapshot'):
            with self.subTest(kind=kind):
                app, provider, link, assignment = self.other_organization_measurement('capacity-' + kind)
                with patch.dict(RECORD_LIMITS, {kind: 2}):
                    if kind == 'link':
                        command = self.link_command | {'campaign_id': link['binding']['campaign_id'], 'request_id': 'second'}
                        expected = app.create_link(command)
                        replay = lambda: app.create_link(command)
                        overflow = lambda: app.create_link(command | {'request_id': 'third'})
                        object_kind = 'link'
                    elif kind == 'assignment':
                        command = {'request_id': 'second', 'link_id': link['id'], 'visit_id': 'second'}
                        expected = app.arrive(command)
                        replay = lambda: app.arrive(command)
                        overflow = lambda: app.arrive(command | {'request_id': 'third', 'visit_id': 'third'})
                        object_kind = 'assignment'
                    elif kind == 'job':
                        second = app.arrive({'request_id': 'second', 'link_id': link['id'], 'visit_id': 'second'})
                        third = app.arrive({'request_id': 'third', 'link_id': link['id'], 'visit_id': 'third'})
                        app.request_sample({'request_id': 'first-job', 'assignment_id': assignment['id'], 'text': 'First'})
                        command = {'request_id': 'second-job', 'assignment_id': second['id'], 'text': 'Second'}
                        expected = app.request_sample(command)
                        replay = lambda: app.request_sample(command)
                        overflow = lambda: app.request_sample({'request_id': 'third-job',
                                                               'assignment_id': third['id'], 'text': 'Third'})
                        object_kind = 'job'
                    else:
                        self.mature()
                        command = {'request_id': 'first', 'link_id': link['id'],
                                   'day_start_ms': self.day, 'supersedes': None}
                        expected = app.snapshot(command)
                        app.snapshot(command | {'request_id': 'second', 'day_start_ms': self.day - DAY_MS})
                        replay = lambda: app.snapshot(command)
                        overflow = lambda: app.snapshot(command | {'request_id': 'third',
                                                                  'day_start_ms': self.day - 2 * DAY_MS})
                        object_kind = 'snapshot'
                    self.assertEqual(replay(), expected)
                    before, calls = self.rows(), list(provider.calls)
                    with self.assertRaises(YouTubeError) as denied:
                        overflow()
                    self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
                    self.assertEqual(self.rows(), before)
                    self.assertEqual(provider.calls, calls)
                    self.assertEqual(app.read(object_kind, expected['id']), expected)

    def test_competing_observations_cannot_overbook_the_last_result_slot(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        link = self.link()
        assignments = [self.arrive(link, key=key) for key in ('first', 'second')]
        jobs = []
        for index, assignment in enumerate(assignments):
            with patch.object(self.app, 'record', side_effect=OSError('Authored response loss')):
                with self.assertRaises(OSError):
                    self.sample(assignment, key='sample-' + str(index))
            jobs.append(self.sample(assignment, key='replay-' + str(index)))
        with patch.dict(RECORD_LIMITS, {'result': 1}):
            def observe(job):
                try:
                    self.app.reconcile(job['id'])
                    return 'accepted'
                except YouTubeError as error:
                    return error.code
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(observe, jobs))
            self.assertEqual(sorted(results), ['accepted', 'measurement_capacity_exhausted'])
            states = [self.app.read('job', job['id']) for job in jobs]
            self.assertEqual(sorted(j['execution_status'] for j in states), ['succeeded', 'unknown'])
            winner = next(j for j in states if j['execution_status'] == 'succeeded')
            before = self.rows()
            self.assertEqual(self.app.reconcile(winner['id']), winner)
            self.assertEqual(self.rows(), before)
            self.mature()
            snapshot = self.snapshot(link)
            self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})
            self.assertIsNone(snapshot['rehearsal_rate'])
        self.assertEqual(len(self.provider.calls), 2)

    def test_empty_mature_manifest_has_no_rate_or_bounds(self):
        link = self.link()
        self.mature()
        result = self.snapshot(link)
        self.assertEqual(result['counts'], {'S': 0, 'F': 0, 'U': 0, 'N': 0})
        self.assertIsNone(result['rehearsal_rate'])
        self.assertIsNone(result['missing_outcome_bounds'])


if __name__ == '__main__':
    unittest.main()
