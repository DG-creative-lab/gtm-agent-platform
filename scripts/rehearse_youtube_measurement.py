"""Run a zero-network local measurement rehearsal, or inspect its saved receipts."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

from acquisition.bootstrap import build, build_youtube, build_youtube_measurement
from acquisition.adapters.youtube_fixture import LocalYouTubeAuthority
from acquisition.adapters.youtube_decision_inputs import BundledDecisionInputs
from acquisition.adapters.demo_task_fixture import FakeDemoTaskProvider
from acquisition.youtube import DAY_MS, WINDOW_MS, GRACE_MS


def inspect(root):
    saved = json.loads((root / 'rehearsal.json').read_text())
    campaigns = build_youtube(root / 'application.sqlite', lambda: saved['clock_seconds'],
        organization='youtube-measurement-rehearsal', authority=LocalYouTubeAuthority('youtube-measurement-rehearsal'),
        read_only=True).campaigns
    app = build_youtube_measurement(campaigns)
    result = {name: app.read('snapshot', saved[name]) for name in ('initial_snapshot', 'corrected_snapshot')}
    result['provider_submissions'] = len(app.provider.calls)
    return result


def run(root):
    if root.exists() and any(root.iterdir()):
        raise ValueError('Choose an empty rehearsal root; use --inspect for saved results')
    root.mkdir(parents=True, exist_ok=True)
    now = [datetime(2026, 11, 28, 10, tzinfo=timezone.utc).timestamp()]
    clock = lambda: now[0]
    org = 'youtube-measurement-rehearsal'
    native = build(root / 'application.sqlite', clock=clock)
    youtube = build_youtube(root / 'application.sqlite', clock, organization=org,
                            authority=LocalYouTubeAuthority(org))
    conversation = native.conversations.create(org, 'rehearsal', 'Authored measurement rehearsal')['id']
    youtube.message({'request_id': 'draft', 'conversation_id': conversation, 'expected_revision': 0,
                     'content': 'Prepare YouTube placements for video editors', 'draft_permission': 'placements'})
    campaign = youtube.campaigns.interactions(conversation)[-1]['campaign_id']
    provider = FakeDemoTaskProvider(clock, receipt_directory=root / 'fake-provider')
    app = build_youtube_measurement(youtube.campaigns, provider=provider)
    source = app.store.source.load(youtube.campaigns.scope)
    creative = source['manifest']['creatives'][0]['version']
    link = app.create_link({'request_id': 'link', 'campaign_id': campaign, 'expected_revision': 1,
                            'placement_id': 'SAMPLE00001', 'creative_version': creative})
    assignments = [app.arrive({'request_id': key, 'link_id': link['id'], 'visit_id': key})
                   for key in ('playable', 'lost-reply', 'no-request')]
    app.request_sample({'request_id': 'first-sample', 'assignment_id': assignments[0]['id'],
                        'text': 'An authored demonstration, never a real product task.'})
    submit = provider.submit
    def accepted_lost(job, text):
        submit(job, text)
        raise TimeoutError('Authored lost acknowledgement')
    provider.submit = accepted_lost
    uncertain = app.request_sample({'request_id': 'second-sample', 'assignment_id': assignments[1]['id'],
                                   'text': 'An authored recovery demonstration.'})
    day = link['created_at_ms'] // DAY_MS * DAY_MS
    now[0] = (day + DAY_MS + WINDOW_MS + GRACE_MS) / 1000
    command = {'request_id': 'snapshot', 'link_id': link['id'], 'day_start_ms': day, 'supersedes': None}
    initial = app.snapshot(command)
    before_recovery = len(provider.calls)
    app.reconcile(uncertain['id'])
    recovery_submissions = len(provider.calls) - before_recovery
    if recovery_submissions:
        raise AssertionError('Reconciliation repeated generation')
    corrected = app.snapshot(command | {'request_id': 'corrected', 'supersedes': initial['id']})
    expected = ({'S': 1, 'F': 1, 'U': 1, 'N': 3}, {'S': 2, 'F': 1, 'U': 0, 'N': 3})
    if (initial['counts'], corrected['counts']) != expected or len(provider.calls) != 2:
        raise AssertionError('The rehearsal did not preserve its independent counts and effect bounds')
    saved = {'schema': 'youtube-measurement-rehearsal/v1', 'initial_snapshot': initial['id'],
             'corrected_snapshot': corrected['id'], 'clock_seconds': now[0]}
    (root / 'rehearsal.json').write_text(json.dumps(saved, indent=2) + '\n')
    child = subprocess.run([sys.executable, '-m', 'scripts.rehearse_youtube_measurement',
                            '--root', str(root), '--inspect'], capture_output=True, text=True, timeout=30)
    if child.returncode:
        raise RuntimeError(child.stderr)
    reopened = json.loads(child.stdout)
    if (reopened['initial_snapshot'] != initial or reopened['corrected_snapshot'] != corrected
            or reopened['provider_submissions'] != 0):
        raise AssertionError('Fresh-process inspection changed evidence or repeated generation')
    report = {'schema': 'youtube-measurement-rehearsal-result/v1', 'mode': 'LOCAL_FAKE_PROVIDER_REHEARSAL',
              'initial_counts': initial['counts'], 'initial_rate': initial['rehearsal_rate'],
              'initial_bounds': initial['missing_outcome_bounds'], 'corrected_counts': corrected['counts'],
              'corrected_rate': corrected['rehearsal_rate'], 'provider_submissions': len(provider.calls),
              'recovery_submissions': recovery_submissions, 'fresh_process_equal': True, 'participant_support': 0,
              'snapshots': saved}
    (root / 'results.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--inspect', action='store_true')
    args = parser.parse_args()
    print(json.dumps(inspect(args.root) if args.inspect else run(args.root), indent=2))


if __name__ == '__main__':
    main()
