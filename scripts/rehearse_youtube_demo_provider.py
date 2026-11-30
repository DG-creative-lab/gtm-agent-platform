"""Offline ElevenLabs protocol rehearsal. Authored replies and test-tone audio only."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from acquisition.bootstrap import build, build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider
from acquisition.adapters.elevenlabs_demo import ElevenLabsDemoProvider
from acquisition.adapters.local_demo_funding import RehearsalDemoFunding
from acquisition.youtube import DAY_MS, WINDOW_MS, GRACE_MS, YouTubeError


ORG = 'youtube-provider-rehearsal'
TEXT = 'An authored protocol check, never a genuine product demonstration.'


class AuthoredHTTP:
    def __init__(self):
        self.posts = 0

    def request(self, method, path, key, body, limit):
        if (method, path) == ('GET', '/v1/user'):
            return 200, {}, b'{"workspace_id":"authored-workspace"}'
        if method != 'POST' or not path.startswith('/v1/text-to-speech/authored-voice?'):
            raise AssertionError('Unexpected provider protocol request')
        self.posts += 1
        return 200, {'request-id': 'authored-request-' + str(self.posts), 'character-cost': '0.5'}, FakeDemoTaskProvider.wav(sample_rate=16000)


class NoHTTP:
    def request(self, *args):
        raise AssertionError('Inspection and recovery must never contact a provider')


def open_app(root, clock, transport, *, key=None, read_only=False, allow_funding=False):
    campaigns = build_youtube(root / 'application.sqlite', clock, organization=ORG,
        authority=LocalYouTubeAuthority(ORG), read_only=read_only).campaigns
    provider = ElevenLabsDemoProvider(account='authored-workspace', connection_id='authored-connection',
        connection_generation=1, voice_id='authored-voice', receipt_directory=root / 'captured-replies',
        api_key=key, clock=clock, transport=transport)
    funding = RehearsalDemoFunding(campaigns.scope, campaigns.actor, provider.descriptor()) if allow_funding else None
    return build_youtube_measurement(campaigns, provider=provider, external_rehearsal=True, funding_authority=funding)


def recover(root):
    saved = json.loads((root / 'rehearsal.json').read_text())
    app = open_app(root, lambda: saved['clock_seconds'], NoHTTP())
    job = app.reconcile(saved['unknown_job'])
    if job['execution_status'] != 'succeeded':
        raise AssertionError('Captured provider reply did not recover')
    output = app.read_output(job['id'])
    (root / 'recovered-test-tone.wav').write_bytes(output)
    corrected = app.snapshot({'request_id': 'corrected-snapshot', 'link_id': saved['link'],
        'day_start_ms': saved['day_start_ms'], 'supersedes': saved['initial_snapshot']})
    saved['corrected_snapshot'] = corrected['id']
    (root / 'rehearsal.json').write_text(json.dumps(saved, indent=2) + '\n')
    return {'counts': corrected['counts'], 'output_sha256': hashlib.sha256(output).hexdigest(),
            'provider_submissions': 0, 'participant_support': corrected['participant_support']}


def inspect(root):
    saved = json.loads((root / 'rehearsal.json').read_text())
    app = open_app(root, lambda: saved['clock_seconds'], NoHTTP(), read_only=True)
    return {'allowance': app.read('allowance', saved['allowance']),
            'initial': app.read('snapshot', saved['initial_snapshot']),
            'corrected': app.read('snapshot', saved['corrected_snapshot']),
            'output_sha256': hashlib.sha256(app.read_output(saved['unknown_job'])).hexdigest(),
            'provider_submissions': 0}


def run(root):
    if root.exists() and any(root.iterdir()):
        raise ValueError('Use an empty rehearsal root, or --inspect for saved records')
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    now = [1795946400.0]  # Explicit authored fixture, 29 November 2026 UTC.
    clock = lambda: now[0]
    native = build(root / 'application.sqlite', clock=clock)
    youtube = build_youtube(root / 'application.sqlite', clock, organization=ORG, authority=LocalYouTubeAuthority(ORG))
    conversation = native.conversations.create(ORG, 'protocol', 'Authored provider protocol rehearsal')['id']
    youtube.message({'request_id': 'draft', 'conversation_id': conversation, 'expected_revision': 0,
                     'content': 'Prepare YouTube placements for video editors', 'draft_permission': 'placements'})
    campaign = youtube.campaigns.interactions(conversation)[-1]['campaign_id']
    http = AuthoredHTTP()
    app = open_app(root, clock, http, key='authored-stub-credential', allow_funding=True)
    creative = app.store.source.load(youtube.campaigns.scope)['manifest']['creatives'][0]['version']
    link = app.create_link({'request_id': 'link', 'campaign_id': campaign, 'expected_revision': 1,
                           'placement_id': 'SAMPLE00001', 'creative_version': creative})
    allowance = app.create_allowance({'request_id': 'allowance', 'link_id': link['id'], 'max_jobs': 2,
        'max_input_bytes': 200, 'max_total_input_bytes': 400, 'expires_at_ms': int((clock() + 3600) * 1000),
        'provider_data_use': 'text-processing-and-provider-history'})
    arrivals = [app.arrive({'request_id': k, 'link_id': link['id'], 'visit_id': k}) for k in ('first', 'lost', 'denied')]
    def command(index):
        return {'request_id': 'sample-' + str(index), 'assignment_id': arrivals[index]['id'],
                'allowance_id': allowance['id'], 'text': TEXT}
    first = app.request_sample(command(0))
    (root / 'first-test-tone.wav').write_bytes(app.read_output(first['id']))
    record = app.record
    def lost_write(*args):
        raise OSError('Authored application receipt loss after capture')
    app.record = lost_write
    try:
        app.request_sample(command(1))
    except OSError:
        pass
    finally:
        app.record = record
    unknown = app.request_sample(command(1))
    try:
        app.request_sample(command(2))
    except YouTubeError as error:
        if error.code != 'demo_allowance_exhausted':
            raise
    else:
        raise AssertionError('A third task exceeded its owner allowance')
    if http.posts != 2 or unknown['execution_status'] != 'unknown':
        raise AssertionError('The rehearsal did not preserve its effect count and uncertainty')
    day = link['created_at_ms'] // DAY_MS * DAY_MS
    now[0] = (day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000
    initial = app.snapshot({'request_id': 'initial-snapshot', 'link_id': link['id'], 'day_start_ms': day, 'supersedes': None})
    saved = {'clock_seconds': now[0], 'day_start_ms': day, 'link': link['id'], 'allowance': allowance['id'],
             'unknown_job': unknown['id'], 'initial_snapshot': initial['id']}
    (root / 'rehearsal.json').write_text(json.dumps(saved, indent=2) + '\n')
    child = subprocess.run([sys.executable, '-m', 'scripts.rehearse_youtube_demo_provider',
        '--root', str(root), '--recover'], capture_output=True, text=True, timeout=30)
    if child.returncode:
        raise RuntimeError(child.stderr)
    recovered = json.loads(child.stdout)
    if initial['counts'] != {'S': 1, 'F': 0, 'U': 2, 'N': 3} or recovered['counts'] != {'S': 2, 'F': 0, 'U': 1, 'N': 3}:
        raise AssertionError('Rehearsal cohort counts changed')
    reopened = inspect(root)
    if reopened['output_sha256'] != recovered['output_sha256'] or reopened['provider_submissions'] != 0:
        raise AssertionError('Saved private output did not reopen exactly')
    report = {'schema': 'youtube-demo-provider-rehearsal/v1', 'mode': 'AUTHORED_HTTP_PROTOCOL_TEST',
              'genuine_generation_verified': False, 'initial_counts': initial['counts'], 'corrected_counts': recovered['counts'],
              'stub_post_count': http.posts, 'recovery_submissions': 0, 'participant_support': 0,
              'reserved_jobs': reopened['allowance']['reserved_jobs'], 'fresh_process_recovery': True,
              'output_sha256': recovered['output_sha256']}
    (root / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--inspect', action='store_true')
    mode.add_argument('--recover', action='store_true')
    args = parser.parse_args()
    print(json.dumps(inspect(args.root) if args.inspect else recover(args.root) if args.recover else run(args.root), indent=2))


if __name__ == '__main__':
    main()
