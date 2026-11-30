"""Native owner admission and ElevenLabs protocol conformance with authored HTTP replies."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import base64
import hashlib
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Barrier
from types import SimpleNamespace
import unittest
import wave
from unittest.mock import patch

from acquisition.bootstrap import build, build_youtube, build_youtube_measurement
from acquisition.contracts import NotFound, canonical, digest
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.youtube_decision_inputs import BundledDecisionInputs
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider
from acquisition.adapters.elevenlabs_demo import ElevenLabsDemoProvider, ElevenLabsHTTP, BASE
from acquisition.adapters.local_demo_funding import RehearsalDemoFunding
from acquisition.youtube import YouTubeError, EXTERNAL_MEASUREMENT, DAY_MS, WINDOW_MS, GRACE_MS, measurement_summary


TEXT = 'A short authored sample for a fictional editing tool.'
KEY = 'authored-test-credential-not-a-real-key'


class AuthoredElevenHTTP:
    def __init__(self, namespace='authored'):
        self.calls, self.bodies = [], []
        self.on_get = self.on_post = None
        self.reply = None
        self.account = 'authored-workspace'
        self.namespace = namespace

    def request(self, method, path, key, body, limit):
        self.calls.append((method, path))
        if method == 'GET':
            if self.on_get:
                self.on_get()
            return 200, {}, json.dumps({'workspace_id': self.account}).encode()
        self.bodies.append(body)
        if self.on_post:
            self.on_post()
        return deepcopy(self.reply) if self.reply else (200,
            {'request-id': self.namespace + '-receipt-' + str(len(self.bodies)), 'character-cost': '0.5'},
            FakeDemoTaskProvider.wav(sample_rate=16000))


class YouTubeDemoProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = self.enterContext(TemporaryDirectory())
        self.path = Path(self.temp) / 'app.sqlite'
        self.day = (1795827600000 // DAY_MS) * DAY_MS
        self.now = [self.day / 1000 + 3600]
        self.clock = lambda: self.now[0]
        self.flow = self.make_flow('A')

    def make_flow(self, organization, connection='owner-connection', voice='authored-voice'):
        native = build(self.path, clock=self.clock)
        authority = LocalYouTubeAuthority(organization)
        youtube = build_youtube(self.path, self.clock, organization=organization, authority=authority)
        conversation = native.conversations.create(organization, 'youtube', 'Voice campaign')['id']
        youtube.message({'request_id': 'draft', 'conversation_id': conversation, 'expected_revision': 0,
                         'content': 'Prepare YouTube placements for video editors', 'draft_permission': 'placements'})
        campaign = youtube.campaigns.interactions(conversation)[-1]['campaign_id']
        http = AuthoredElevenHTTP(organization)
        provider = ElevenLabsDemoProvider(account='authored-workspace', connection_id=connection,
            connection_generation=1, voice_id=voice, receipt_directory=Path(self.temp) / ('receipts-' + organization),
            api_key=KEY, clock=self.clock, transport=http)
        funding = RehearsalDemoFunding(youtube.campaigns.scope, youtube.campaigns.actor, provider.descriptor())
        app = build_youtube_measurement(youtube.campaigns, provider=provider, external_rehearsal=True, funding_authority=funding)
        creative = BundledDecisionInputs(Path('.')).load(youtube.campaigns.scope)['manifest']['creatives'][0]['version']
        link = app.create_link({'request_id': 'link-' + voice, 'campaign_id': campaign, 'expected_revision': 1,
                               'placement_id': 'SAMPLE00001', 'creative_version': creative})
        return SimpleNamespace(app=app, youtube=youtube, authority=authority, provider=provider, http=http,
                               link=link, allowance=None, organization=organization, funding=funding)

    def allowance(self, flow=None, **limits):
        f = flow or self.flow
        value = {'request_id': 'allowance', 'link_id': f.link['id'], 'max_jobs': 10, 'max_input_bytes': 200,
                 'max_total_input_bytes': 2000, 'expires_at_ms': int((self.clock() + 3600) * 1000),
                 'provider_data_use': 'text-processing-and-provider-history'} | limits
        f.allowance = f.app.create_allowance(value)
        return f.allowance

    def arrive(self, key='first', flow=None):
        f = flow or self.flow
        return f.app.arrive({'request_id': key, 'link_id': f.link['id'], 'visit_id': key})

    def command(self, assignment, key='sample', text=TEXT, flow=None):
        f = flow or self.flow
        return {'request_id': key, 'assignment_id': assignment['id'], 'text': text,
                'allowance_id': f.allowance['id']}

    def rows(self):
        with self.flow.app.store.database.connect() as db:
            return [tuple(row) for row in db.execute('SELECT * FROM youtube_requests ORDER BY rowid')]

    def reopened(self, flow=None, *, key=None):
        f = flow or self.flow
        http = AuthoredElevenHTTP()
        d = f.provider.descriptor()
        provider = ElevenLabsDemoProvider(account=d['account'], connection_id=d['connection_id'],
            connection_generation=d['connection_generation'], voice_id=d['voice_id'],
            receipt_directory=f.provider.directory, api_key=key, clock=self.clock, transport=http)
        app = build_youtube_measurement(f.youtube.campaigns, provider=provider, external_rehearsal=True)
        return app, http

    def test_success_replay_private_output_and_keyless_reopen(self):
        allowance = self.allowance()
        command = self.command(self.arrive())
        saved = self.flow.app.request_sample(command)
        self.assertEqual(saved['execution_status'], 'succeeded')
        output = saved['observations'][0]['output']
        self.assertEqual(output['sample_rate_hz'], 16000)
        self.assertEqual(output['verifier'], 'bounded-wav-parser/v2')
        metadata = saved['observations'][0]['provider_metadata']
        self.assertEqual(metadata['reported_credits'], '0.5')
        self.assertEqual(metadata['diagnostic_code'], 'response_received')
        body = self.flow.http.bodies[0]
        self.assertEqual(json.loads(body)['text'], TEXT)
        self.assertEqual(json.loads(body)['model_id'], 'eleven_flash_v2_5')
        expected = digest({'method': 'POST', 'url': BASE + '/v1/text-to-speech/authored-voice?output_format=wav_16000&enable_logging=true',
                           'body_sha256': hashlib.sha256(body).hexdigest()})
        self.assertEqual(saved['request_sha256'], expected)
        self.assertEqual(metadata['request_sha256'], expected)
        self.assertEqual(len(self.flow.http.bodies), 1)
        before = self.rows()
        reopened, http = self.reopened()
        self.assertEqual(reopened.request_sample(command), saved)
        self.assertEqual(reopened.reconcile(saved['id']), saved)
        self.assertEqual(reopened.read_output(saved['id']), FakeDemoTaskProvider.wav(sample_rate=16000))
        campaigns = build_youtube(self.path, self.clock, organization='A', authority=self.flow.authority, read_only=True).campaigns
        inspection = build_youtube_measurement(campaigns, provider=reopened.provider, external_rehearsal=True)
        self.assertEqual(inspection.read_output(saved['id']), FakeDemoTaskProvider.wav(sample_rate=16000))
        self.assertEqual(http.calls, [])
        self.assertEqual(self.rows(), before)
        projection = reopened.read('allowance', allowance['id'])
        self.assertEqual((projection['reserved_jobs'], projection['reserved_input_bytes']), (1, len(TEXT.encode())))
        self.assertFalse(projection['provider_billing_verified'])
        for private in (TEXT, KEY):
            self.assertNotIn(private, canonical(self.rows()))
            self.assertTrue(all(private.encode() not in path.read_bytes() for path in self.flow.provider.directory.iterdir()))
        self.assertTrue(all(path.stat().st_mode & 0o777 == 0o600 for path in self.flow.provider.directory.iterdir()))
        self.now[0] = (self.day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000
        snapshot = reopened.snapshot({'request_id': 'snapshot', 'link_id': self.flow.link['id'],
                                     'day_start_ms': self.day, 'supersedes': None})
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 0, 'N': 1})
        self.assertEqual(snapshot['coverage_basis'], 'closed_local_external_provider_rehearsal')
        self.assertEqual(snapshot['participant_support'], 0)
        self.assertIsNone(snapshot['posterior_update'])

    def test_wrong_sample_rate_is_unknown_without_audio_or_success_support(self):
        for rate in (8000, 48000):
            with self.subTest(rate=rate):
                f = self.make_flow('rate-' + str(rate))
                self.allowance(f, max_jobs=1)
                content = FakeDemoTaskProvider.wav(sample_rate=rate)
                with wave.open(BytesIO(content), 'rb') as decoded:
                    self.assertEqual(decoded.getframerate(), rate)
                f.http.reply = (200, {'request-id': 'wrong-rate-' + str(rate), 'character-cost': '0.5'}, content)
                command = self.command(self.arrive(flow=f), flow=f)
                saved = f.app.request_sample(command)
                self.assertEqual(saved['execution_status'], 'unknown')
                observation = saved['observations'][0]
                self.assertIsNone(observation['output'])
                self.assertEqual(observation['provider_metadata']['diagnostic_code'], 'provider_output_unverified')
                calls = list(f.http.calls)
                self.assertEqual(f.app.request_sample(command), saved)
                self.assertEqual(f.app.reconcile(saved['id']), saved)
                self.assertEqual(f.http.calls, calls)
                self.assertEqual(f.app.read('allowance', f.allowance['id'])['reserved_jobs'], 1)
                with self.assertRaises(YouTubeError):
                    f.app.read_output(saved['id'])
                self.assertTrue(all(base64.b64encode(content) not in p.read_bytes()
                                    for p in f.provider.directory.iterdir()))
                self.now[0] = (self.day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000
                snapshot = f.app.snapshot({'request_id': 'snapshot', 'link_id': f.link['id'],
                                          'day_start_ms': self.day, 'supersedes': None})
                self.assertEqual(snapshot['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
                self.assertIsNone(snapshot['rehearsal_rate'])
                self.now[0] = self.day / 1000 + 3600

    def test_job_and_input_allowances_deny_before_account_read_or_submission(self):
        for limit in ('max_jobs', 'max_total_input_bytes'):
            with self.subTest(limit=limit):
                f = self.make_flow('scope-' + limit)
                limits = {limit: 1 if limit == 'max_jobs' else len(TEXT.encode())}
                if limit == 'max_total_input_bytes':
                    limits['max_input_bytes'] = len(TEXT.encode())
                self.allowance(f, **limits)
                first = f.app.request_sample(self.command(self.arrive(flow=f), flow=f))
                second = self.command(self.arrive('second', f), key='second', flow=f)
                before, calls = self.rows(), list(f.http.calls)
                with self.assertRaises(YouTubeError) as denied:
                    f.app.request_sample(second)
                self.assertEqual(denied.exception.code, 'demo_allowance_exhausted')
                self.assertEqual(f.http.calls, calls)
                self.assertEqual(self.rows(), before)
                self.assertEqual(f.app.read('job', first['id'])['execution_status'], 'succeeded')

    def test_utf8_bytes_not_character_count_and_missing_data_use_are_checked(self):
        with self.assertRaises(YouTubeError):
            self.allowance(provider_data_use='not-reviewed')
        self.allowance(max_input_bytes=100)
        command = self.command(self.arrive(), text='é' * 60)
        before = self.rows()
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.request_sample(command)
        self.assertEqual(denied.exception.code, 'demo_allowance_exhausted')
        self.assertEqual(self.flow.http.calls, [])
        self.assertEqual(self.rows(), before)

    def test_revocation_expiry_and_generation_change_deny_new_work(self):
        for case in ('revoked', 'expired', 'generation'):
            with self.subTest(case=case):
                f = self.make_flow('scope-' + case)
                self.allowance(f, expires_at_ms=int((self.clock() + 10) * 1000))
                command = self.command(self.arrive(flow=f), flow=f)
                if case == 'revoked':
                    f.app.revoke_allowance({'request_id': 'revoke', 'allowance_id': f.allowance['id']})
                elif case == 'expired':
                    self.now[0] += 11
                else:
                    f.authority.generation += 1
                before = self.rows()
                with self.assertRaises(YouTubeError) as denied:
                    f.app.request_sample(command)
                self.assertEqual(denied.exception.code, 'demo_allowance_unavailable')
                self.assertEqual(f.http.calls, [])
                self.assertEqual(self.rows(), before)

    def test_revocation_during_account_preflight_is_rechecked_before_job_write(self):
        allowance = self.allowance()
        command = self.command(self.arrive())
        self.flow.http.on_get = lambda: self.flow.app.revoke_allowance({'request_id': 'revoke', 'allowance_id': allowance['id']})
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.request_sample(command)
        self.assertEqual(denied.exception.code, 'demo_allowance_unavailable')
        self.assertEqual([m for m, _ in self.flow.http.calls], ['GET'])
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 0)

    def test_allowance_expiry_during_dispatch_write_rolls_back_the_marker(self):
        for boundary in ('expiry', 'funding-generation'):
            with self.subTest(boundary=boundary):
                f = self.make_flow('commit-' + boundary)
                self.allowance(f, expires_at_ms=int((self.clock() + 10) * 1000))
                command = self.command(self.arrive(flow=f), flow=f)
                put = f.app.store.put
                def expires(db, scope, kind, key, value, **kwargs):
                    saved = put(db, scope, kind, key, value, **kwargs)
                    if kind == 'dispatch':
                        if boundary == 'expiry':
                            self.now[0] += 11
                        else:
                            f.funding.generation += 1
                    return saved
                with patch.object(f.app.store, 'put', side_effect=expires):
                    with self.assertRaises(YouTubeError) as denied:
                        f.app.request_sample(command)
                self.assertEqual(denied.exception.code, 'demo_allowance_unavailable')
                self.assertEqual(f.http.bodies, [])
                saved = f.app.request_sample(command)
                self.assertEqual(saved['execution_status'], 'reserved')
                self.assertFalse(saved['dispatch_recorded'])

    def test_draft_permission_alone_cannot_create_or_use_a_funding_allowance(self):
        before = self.rows()
        with patch.object(self.flow.app.store, 'funding_authority', None):
            with self.assertRaises(YouTubeError) as denied:
                self.allowance()
        self.assertEqual(denied.exception.code, 'demo_funding_unavailable')
        self.assertEqual(self.rows(), before)
        allowance = self.allowance()
        command = self.command(self.arrive())
        self.flow.http.on_get = lambda: setattr(self.flow.funding, 'enabled', False)
        with self.assertRaises(PermissionError):
            self.flow.app.request_sample(command)
        self.assertTrue(self.flow.authority.enabled)
        self.assertEqual(self.flow.http.bodies, [])
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 0)

    def test_new_funding_session_does_not_reactivate_old_allowances(self):
        self.allowance()
        command = self.command(self.arrive())
        saved = self.flow.app.request_sample(command)
        other_command = self.command(self.arrive('other'), key='other')
        self.flow.app.store.funding_authority = RehearsalDemoFunding(self.flow.app.scope, self.flow.app.actor,
                                                                   self.flow.provider.descriptor())
        before, calls = self.rows(), list(self.flow.http.calls)
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.request_sample(other_command)
        self.assertEqual(denied.exception.code, 'demo_allowance_unavailable')
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.flow.http.calls, calls)
        self.assertEqual(self.flow.app.request_sample(command), saved)
        fresh = self.allowance(request_id='fresh-owner-session')
        accepted = self.flow.app.request_sample(other_command | {'allowance_id': fresh['id']})
        self.assertEqual(accepted['execution_status'], 'succeeded')

    def test_account_mismatch_leaves_no_job_and_can_retry_with_a_valid_connection(self):
        allowance = self.allowance()
        command = self.command(self.arrive())
        self.flow.http.account = 'different-workspace'
        before = self.rows()
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.request_sample(command)
        self.assertEqual(denied.exception.code, 'demo_provider_account_mismatch')
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 0)
        self.flow.http.account = 'authored-workspace'
        self.assertEqual(self.flow.app.request_sample(command)['execution_status'], 'succeeded')
        self.assertEqual(len(self.flow.http.bodies), 1)

    def test_unknown_rejections_and_invalid_audio_keep_quota_and_diagnostics(self):
        cases = [(None, {}, None, 'provider_request_failed', None),
                 (429, {'request-id': 'limited'}, KEY.encode(), 'provider_http_429', None),
                 (200, {}, FakeDemoTaskProvider.wav(sample_rate=16000), 'provider_receipt_missing', None),
                 (200, {'request-id': 'bad-audio', 'character-cost': '0.5'}, KEY.encode(), 'provider_output_unverified', '0.5')]
        for i, (status, headers, body, diagnostic, credits) in enumerate(cases):
            with self.subTest(diagnostic=diagnostic):
                f = self.make_flow('unknown-' + str(i))
                self.allowance(f, max_jobs=1)
                f.http.reply = (status, headers, body)
                command = self.command(self.arrive(flow=f), flow=f)
                job = f.app.request_sample(command)
                self.assertEqual(job['execution_status'], 'unknown')
                self.assertEqual(job['observations'][0]['provider_metadata']['diagnostic_code'], diagnostic)
                self.assertEqual(job['observations'][0]['provider_metadata']['reported_credits'], credits)
                self.assertEqual(f.app.request_sample(command), job)
                self.assertEqual(f.app.reconcile(job['id']), job)
                next_command = self.command(self.arrive('next', f), key='next', flow=f)
                with self.assertRaises(YouTubeError):
                    f.app.request_sample(next_command)
                self.assertEqual(len(f.http.bodies), 1)
                self.assertEqual(f.app.read('allowance', f.allowance['id'])['reserved_jobs'], 1)
                self.assertNotIn(KEY, canonical(self.rows()))
                self.assertTrue(all(KEY.encode() not in base64.b64decode(json.loads(path.read_text())['payload']['response']['content'])
                                    for path in f.provider.directory.glob('*.receipt')
                                    if json.loads(path.read_text())['payload']['response']['content'] is not None))

    def test_parallel_calls_share_one_allowance(self):
        allowance = self.allowance(max_jobs=1)
        commands = [self.command(self.arrive(key), key=key) for key in ('first', 'second')]
        gate = Barrier(2)
        self.flow.http.on_get = lambda: gate.wait(timeout=5)
        def attempt(command):
            try:
                return self.flow.app.request_sample(command)['execution_status']
            except YouTubeError as error:
                return error.code
        with ThreadPoolExecutor(max_workers=2) as pool:
            result = list(pool.map(attempt, commands))
        self.assertEqual(sorted(result), ['demo_allowance_exhausted', 'succeeded'])
        self.assertEqual(len(self.flow.http.bodies), 1)
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 1)

    def test_lost_application_write_recovers_in_fresh_process_without_a_key_or_post(self):
        allowance = self.allowance(max_jobs=1, expires_at_ms=int((self.clock() + 10) * 1000))
        command = self.command(self.arrive())
        with patch.object(self.flow.app, 'record', side_effect=OSError('Authored receipt write failure')):
            with self.assertRaises(OSError):
                self.flow.app.request_sample(command)
        job = self.flow.app.request_sample(command)
        self.assertEqual(job['execution_status'], 'unknown')
        with self.assertRaises(YouTubeError) as unavailable:
            self.flow.app.read_output(job['id'])
        self.assertEqual(unavailable.exception.code, 'demo_output_unavailable')
        self.flow.app.revoke_allowance({'request_id': 'revoke', 'allowance_id': allowance['id']})
        self.now[0] += 11
        code = """import json, sys
from acquisition.bootstrap import build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.elevenlabs_demo import ElevenLabsDemoProvider
attempts=[]
def guard(event,args):
    if event.startswith('socket.'):
        attempts.append(event)
        raise AssertionError('Recovery must not contact a provider')
sys.addaudithook(guard)
clock=lambda:float(sys.argv[2])
campaigns=build_youtube(sys.argv[1],clock,organization='A',authority=LocalYouTubeAuthority('A')).campaigns
provider=ElevenLabsDemoProvider(account='authored-workspace',connection_id='owner-connection',connection_generation=1,
    voice_id='authored-voice',receipt_directory=sys.argv[3],clock=clock)
app=build_youtube_measurement(campaigns,provider=provider,external_rehearsal=True)
job=app.reconcile(sys.argv[4])
print(json.dumps({'job':job,'attempts':attempts,'bytes':len(app.read_output(job['id']))}))
"""
        child = subprocess.run([sys.executable, '-c', code, str(self.path), str(self.clock()),
                                str(self.flow.provider.directory), job['id']], env=dict(os.environ, PYTHONPATH='src'),
                               capture_output=True, text=True, timeout=20)
        self.assertEqual(child.returncode, 0, child.stderr)
        result = json.loads(child.stdout)
        self.assertEqual(result['attempts'], [])
        self.assertEqual(result['job']['execution_status'], 'succeeded')
        self.assertEqual(result['job']['observations'][0]['output']['sample_rate_hz'], 16000)
        self.assertEqual(result['bytes'], len(FakeDemoTaskProvider.wav(sample_rate=16000)))
        self.assertEqual(len(self.flow.http.bodies), 1)
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 1)

    def test_receipt_capture_failure_stays_unknown_without_resubmission(self):
        self.allowance(max_jobs=1)
        command = self.command(self.arrive())
        with patch('acquisition.adapters.elevenlabs_demo.os.link', side_effect=OSError('Authored lost capture')):
            saved = self.flow.app.request_sample(command)
        self.assertEqual(saved['execution_status'], 'unknown')
        app, http = self.reopened()
        self.assertEqual(app.request_sample(command)['id'], saved['id'])
        self.assertEqual(app.reconcile(saved['id'])['execution_status'], 'unknown')
        self.assertEqual(http.calls, [])
        self.assertEqual(len(self.flow.http.bodies), 1)

    def test_cached_wrong_rate_is_rechecked_before_native_recovery(self):
        self.allowance(max_jobs=1)
        assignment = self.arrive()
        command = self.command(assignment)
        with patch.object(self.flow.app, 'record', side_effect=OSError('Authored lost native write')):
            with self.assertRaises(OSError):
                self.flow.app.request_sample(command)
        saved = self.flow.app.request_sample(command)
        # Model a reply captured by the old adapter, before sample-rate enforcement.
        frozen = self.flow.app.store.observation_job(self.flow.app.scope, self.flow.app.actor, saved['id'])
        _, path = self.flow.provider.paths(frozen)
        envelope = json.loads(path.read_text())
        envelope['payload']['response']['content'] = base64.b64encode(FakeDemoTaskProvider.wav()).decode()
        envelope['sha256'] = digest(envelope['payload'])
        path.write_text(json.dumps(envelope))
        app, http = self.reopened()
        recovered = app.reconcile(saved['id'])
        self.assertEqual(recovered['execution_status'], 'unknown')
        self.assertEqual(recovered['observations'][0]['reason_code'], 'output_unverified')
        self.assertIsNone(recovered['observations'][0]['output'])
        self.assertEqual(app.reconcile(saved['id']), recovered)
        with self.assertRaises(YouTubeError):
            app.read_output(saved['id'])
        self.assertEqual(http.calls, [])
        self.assertEqual(len(self.flow.http.bodies), 1)

    def test_native_attestation_and_new_snapshots_require_the_pinned_rate(self):
        self.allowance()
        assignment = self.arrive()
        saved = self.flow.app.request_sample(self.command(assignment))
        frozen = self.flow.app.store.observation_job(self.flow.app.scope, self.flow.app.actor, saved['id'])
        response = self.flow.provider.observe(frozen)
        observation = saved['observations'][0]
        wrong = observation['output'] | {'sample_rate_hz': 8000}
        before = self.rows()
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.store.observe(self.flow.app.scope, self.flow.app.actor, saved['id'], response, wrong)
        self.assertEqual(denied.exception.code, 'invalid_verified_output')
        self.assertEqual(self.rows(), before)
        legacy = deepcopy(observation)
        legacy['output'].pop('sample_rate_hz')
        legacy['output']['verifier'] = 'bounded-wav-parser/v1'
        for output in (legacy['output'], wrong):
            with self.subTest(output=output):
                report = measurement_summary(self.flow.link['binding'], self.day, [assignment],
                    {assignment['id']: saved}, [observation | {'output': output}],
                    self.day + DAY_MS + WINDOW_MS + GRACE_MS)
                self.assertEqual(report['counts'], {'S': 0, 'F': 0, 'U': 1, 'N': 1})
                self.assertIsNone(report['rehearsal_rate'])
        self.assertEqual(self.flow.app.read('job', saved['id']), saved)

    def test_allowance_creation_rolls_back_and_foreign_ids_cannot_contact_provider(self):
        before = self.rows()
        with patch.object(self.flow.app.store, 'finish', side_effect=OSError('Authored journal fault')):
            with self.assertRaises(OSError):
                self.allowance()
        self.assertEqual(self.rows(), before)
        self.allowance()
        command = self.command(self.arrive())
        before = self.rows()
        put = self.flow.app.store.put
        def fail_after_reservation(db, scope, kind, key, value, **kwargs):
            saved = put(db, scope, kind, key, value, **kwargs)
            if kind == 'job':
                raise OSError('Authored reservation rollback')
            return saved
        with patch.object(self.flow.app.store, 'put', side_effect=fail_after_reservation):
            with self.assertRaises(OSError):
                self.flow.app.request_sample(command)
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.flow.app.read('allowance', self.flow.allowance['id'])['reserved_jobs'], 0)
        self.assertEqual(self.flow.http.bodies, [])
        foreign = self.make_flow('B')
        before = self.rows()
        with self.assertRaises(NotFound):
            foreign.app.request_sample(command)
        with self.assertRaises(NotFound):
            foreign.app.read('allowance', self.flow.allowance['id'])
        self.assertEqual(foreign.http.calls, [])
        self.assertEqual(self.rows(), before)
        own_assignment = self.arrive(flow=foreign)
        before = self.rows()
        with self.assertRaises(NotFound):
            foreign.app.request_sample(command | {'assignment_id': own_assignment['id']})
        self.assertEqual(foreign.http.calls, [])
        self.assertEqual(self.rows(), before)

    def test_global_receipt_ownership_ignores_connection_identity(self):
        self.allowance()
        first = self.flow.app.request_sample(self.command(self.arrive()))
        foreign = self.make_flow('B', connection='another-connection')
        self.allowance(foreign)
        command = self.command(self.arrive(flow=foreign), flow=foreign)
        foreign.http.reply = (200, {'request-id': first['observations'][0]['provider_receipt_id'],
                                   'character-cost': '0.5'}, FakeDemoTaskProvider.wav(sample_rate=16000))
        with self.assertRaises(YouTubeError) as denied:
            foreign.app.request_sample(command)
        self.assertEqual(denied.exception.code, 'measurement_provider_receipt_conflict')
        unknown = foreign.app.request_sample(command)
        self.assertEqual(unknown['execution_status'], 'unknown')
        self.assertEqual(self.flow.app.read('job', first['id'])['execution_status'], 'succeeded')
        self.assertEqual(len(foreign.http.bodies), 1)

    def test_voice_configs_do_not_share_a_measurement_partition_and_route_is_opt_in(self):
        other = self.make_flow('A', voice='different-voice')
        self.assertEqual(self.flow.link['binding']['measurement_version'], EXTERNAL_MEASUREMENT)
        self.assertNotEqual(self.flow.link['binding']['task_config_sha256'], other.link['binding']['task_config_sha256'])
        with self.assertRaises(YouTubeError):
            build_youtube_measurement(self.flow.youtube.campaigns, provider=self.flow.provider)
        self.assertEqual(self.flow.http.calls, [])
        default = build_youtube_measurement(self.flow.youtube.campaigns)
        self.assertEqual(default.provider_identity()['mode'], 'fake')

    def test_result_capacity_denial_precedes_account_metadata_and_generation(self):
        from acquisition.adapters.sqlite.youtube_measurement import RECORD_LIMITS
        self.allowance()
        first = self.flow.app.request_sample(self.command(self.arrive()))
        command = self.command(self.arrive('second'), key='second')
        before, calls = self.rows(), list(self.flow.http.calls)
        with patch.dict(RECORD_LIMITS, {'result': 2}):
            with self.assertRaises(YouTubeError) as denied:
                self.flow.app.request_sample(command)
            self.assertEqual(denied.exception.code, 'measurement_capacity_exhausted')
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.flow.http.calls, calls)
        self.assertEqual(self.flow.app.read('job', first['id'])['execution_status'], 'succeeded')

    def test_denied_external_task_is_not_reported_as_a_no_request_failure(self):
        self.allowance(max_jobs=1)
        self.flow.app.request_sample(self.command(self.arrive()))
        with self.assertRaises(YouTubeError):
            self.flow.app.request_sample(self.command(self.arrive('denied'), key='denied'))
        self.now[0] = (self.day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000
        snapshot = self.flow.app.snapshot({'request_id': 'snapshot', 'link_id': self.flow.link['id'],
                                          'day_start_ms': self.day, 'supersedes': None})
        self.assertEqual(snapshot['counts'], {'S': 1, 'F': 0, 'U': 1, 'N': 2})
        self.assertIsNone(snapshot['rehearsal_rate'])
        self.assertEqual(snapshot['missing_outcome_bounds'], [0.5, 1.0])

    def test_private_output_requires_saved_integrity_and_current_authority(self):
        self.allowance()
        saved = self.flow.app.request_sample(self.command(self.arrive()))
        self.flow.authority.enabled = False
        with self.assertRaises(PermissionError):
            self.flow.app.read_output(saved['id'])
        self.flow.authority.enabled = True
        observe = self.flow.provider.observe
        def revoked_during_read(job):
            value = observe(job)
            self.flow.authority.enabled = False
            return value
        with patch.object(self.flow.provider, 'observe', side_effect=revoked_during_read):
            with self.assertRaises(PermissionError):
                self.flow.app.read_output(saved['id'])
        self.flow.authority.enabled = True
        _, path = self.flow.provider.paths(self.flow.app.store.observation_job(self.flow.app.scope, self.flow.app.actor, saved['id']))
        envelope = json.loads(path.read_text())
        envelope['payload']['response']['content'] = base64.b64encode(FakeDemoTaskProvider.wav(sample_rate=16000)[:-4] + b'\x00\x00\x00\x00').decode()
        envelope['sha256'] = digest(envelope['payload'])
        path.write_text(json.dumps(envelope))
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.read_output(saved['id'])
        self.assertEqual(denied.exception.code, 'demo_output_changed')

    def test_malformed_costs_do_not_become_zero_or_expand_work_allowances(self):
        allowance = self.allowance(max_jobs=3)
        for index, cost in enumerate(('-1', 'NaN', '1e-999999999')):
            self.flow.http.reply = (200, {'request-id': 'cost-' + str(index), 'character-cost': cost}, FakeDemoTaskProvider.wav(sample_rate=16000))
            saved = self.flow.app.request_sample(self.command(self.arrive(str(index)), key=str(index)))
            self.assertEqual(saved['execution_status'], 'succeeded')
            self.assertIsNone(saved['observations'][0]['provider_metadata']['reported_credits'])
        self.assertEqual(self.flow.app.read('allowance', allowance['id'])['reserved_jobs'], 3)

    def test_new_allowance_or_connection_cannot_repeat_an_existing_assignment(self):
        self.allowance()
        assignment = self.arrive()
        command = self.command(assignment)
        saved = self.flow.app.request_sample(command)
        second = self.allowance(request_id='another-allowance')
        before, calls = self.rows(), list(self.flow.http.calls)
        with self.assertRaises(YouTubeError) as denied:
            self.flow.app.request_sample(command | {'request_id': 'new-key', 'allowance_id': second['id']})
        self.assertEqual(denied.exception.code, 'measurement_job_conflict')
        with self.assertRaises(YouTubeError):
            self.flow.app.request_sample(command | {'text': 'A changed task'})
        self.assertEqual(self.rows(), before)
        self.assertEqual(self.flow.http.calls, calls)
        self.assertEqual(self.flow.app.read('job', saved['id'])['execution_status'], 'succeeded')

    def test_saved_request_replay_does_not_rebuild_a_new_wire_recipe(self):
        self.allowance()
        command = self.command(self.arrive())
        saved = self.flow.app.request_sample(command)
        reopened, http = self.reopened()
        with patch.object(reopened.provider, 'request_hash', side_effect=AssertionError('Do not rebuild a saved paid request')):
            self.assertEqual(reopened.request_sample(command), saved)
            self.assertEqual(reopened.request_sample(command | {'request_id': 'another-key'}), saved)
        self.assertEqual(http.calls, [])

    def test_offline_protocol_command_recovers_saved_results_and_private_output(self):
        root = Path(self.temp) / 'protocol-command'
        command = [sys.executable, '-m', 'scripts.rehearse_youtube_demo_provider', '--root', str(root)]
        child = subprocess.run(command, env=dict(os.environ, PYTHONPATH='src'), capture_output=True, text=True, timeout=30)
        self.assertEqual(child.returncode, 0, child.stderr)
        report = json.loads(child.stdout)
        self.assertEqual(report['stub_post_count'], 2)
        self.assertEqual(report['recovery_submissions'], 0)
        self.assertEqual(report['participant_support'], 0)
        self.assertFalse(report['genuine_generation_verified'])
        self.assertEqual(report['corrected_counts'], {'S': 2, 'F': 0, 'U': 1, 'N': 3})
        inspected = subprocess.run(command + ['--inspect'], env=dict(os.environ, PYTHONPATH='src'),
                                   capture_output=True, text=True, timeout=30)
        self.assertEqual(inspected.returncode, 0, inspected.stderr)
        self.assertEqual(json.loads(inspected.stdout)['output_sha256'], report['output_sha256'])


class ElevenLabsTransportTests(unittest.TestCase):
    def test_real_redirect_handler_never_forwards_a_key(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from threading import Thread
        seen = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                seen.append(self.path)
                self.send_response(302 if self.path == '/v1/user' else 200)
                self.send_header('Location', '/credential-sink')
                self.end_headers()
                self.wfile.write(KEY.encode())
        server = HTTPServer(('127.0.0.1', 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with patch('acquisition.adapters.elevenlabs_demo.BASE', 'http://127.0.0.1:' + str(server.server_port)):
                status, headers, body = ElevenLabsHTTP().request('GET', '/v1/user', KEY, None, 100)
            self.assertEqual(status, 302)
            self.assertEqual(body, b'')
            self.assertEqual(seen, ['/v1/user'])
            self.assertNotIn(KEY, str(headers))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_successful_reads_are_bounded_before_any_audio_is_retained(self):
        sizes = []
        class Reply:
            status = 200
            headers = {'request-id': 'bounded', 'character-cost': '1'}
            def __enter__(self):
                return self
            def __exit__(self, *args):
                pass
            def read(self, maximum):
                sizes.append(maximum)
                return b'x' * maximum
        transport = ElevenLabsHTTP()
        with patch.object(transport.opener, 'open', return_value=Reply()):
            status, headers, body = transport.request('POST', '/v1/text-to-speech/voice', KEY, b'{}', 100)
        self.assertEqual(sizes, [101])
        self.assertEqual(status, 200)
        self.assertIsNone(body)


if __name__ == '__main__':
    unittest.main()
