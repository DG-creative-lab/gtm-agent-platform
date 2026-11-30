"""Select independent CI layers from the complete Git diff, defaulting to full."""

import json
import os
from pathlib import Path
import re
import subprocess


PRODUCT_PREFIXES = (
    'frontend/', 'config/',
)
PRODUCT_FILES = frozenset({
    'pyproject.toml',
})
BROWSER_PREFIXES = ('frontend/tests/', 'frontend/scripts/')
BROWSER_FILES = frozenset({
    'frontend/playwright.config.ts', 'frontend/browser-smoke.json',
    '.github/workflows/ci.yml', 'scripts/browser_ci_scope.py',
    'scripts/offline_journey_fixture.py',
    # Python helpers imported by browser drivers are part of their harness too.
    'tests/test_preparations.py', 'tests/test_conversations.py',
    'tests/test_conversation_actions.py', 'tests/test_conversational_copy_revision.py',
    'tests/test_copy_revisions.py', 'tests/test_model_copy.py',
    'tests/test_external_outcomes.py', 'tests/test_intake_planning.py',
    'tests/prepared_workspace_fixture.py',
    'tests/browser_workspace.py',
})
FAST_PREFIXES = (
    'tests/', 'scripts/',
)
FAST_FILES = frozenset({
    'Makefile',
})

# Exact leaf ownership, not a filename heuristic. Shared/public APIs, bootstrap,
# schema, HTTP, runtime and new files are deliberately absent and fall back to full.
FOCUSED_COMPONENTS = (
    (frozenset({
        '.github/workflows/ci.yml', 'scripts/browser_ci_scope.py',
        'scripts/run_backend_shard.py', 'tests/test_ci_tools.py',
    }), frozenset({'test_ci_tools', 'test_architecture'}), 'full'),
    (frozenset({
        'src/acquisition/youtube/measurement.py',
        'src/acquisition/youtube/measurement_application.py',
        'src/acquisition/youtube/measurement_ports.py',
        'src/acquisition/youtube/demo_admission.py',
        'src/acquisition/youtube/decisioning.py',
        'src/acquisition/youtube/recommendations.py',
        'src/acquisition/youtube/ranking.py',
        'src/acquisition/adapters/sqlite/youtube_measurement.py',
        'src/acquisition/adapters/demo_task_fixture.py',
        'src/acquisition/adapters/elevenlabs_demo.py',
        'src/acquisition/adapters/local_demo_funding.py',
        'src/acquisition/adapters/youtube_decision_inputs.py',
        'src/acquisition/workflows/youtube_ranking.py',
        'scripts/rehearse_youtube_measurement.py',
        'scripts/rehearse_youtube_demo_provider.py',
        'scripts/evaluate_youtube_contextual.py',
        'scripts/evaluate_youtube_model_ranking.py',
        'scripts/youtube_contextual_fixture.py',
        'scripts/check_youtube_decision_contract.py',
        'config/youtube-contextual-benchmark-v2.json',
        'config/youtube-decision-contract-v1.json',
        'tests/test_youtube_measurement.py', 'tests/test_youtube_demo_provider.py', 'tests/test_youtube_contextual.py',
        'tests/test_youtube_model_ranking.py', 'tests/test_youtube_decision_contract.py',
    }), frozenset({
        'test_youtube_measurement', 'test_youtube_demo_provider', 'test_youtube_contextual', 'test_youtube_model_ranking',
        'test_youtube_decision_contract', 'test_youtube_flow', 'test_workspace_youtube',
        'test_turso_storage', 'test_ci_tools', 'test_architecture',
    }), 'skip'),
)


def focused_checks(paths):
    modules, suites = set(), set()
    for path in paths:
        owner = next((entry for entry in FOCUSED_COMPONENTS if path in entry[0]), None)
        if owner is None:
            return None
        modules.update(owner[1])
        suites.add(owner[2])
    if not modules:
        return None
    return sorted(modules), 'full' if 'full' in suites else 'skip'


def documentation(path):
    # Evidence fixtures and new file types are deliberately not exempted.
    return path in {'README.md', 'AGENTS.md'} or (
        path.startswith('docs/') and not path.startswith('docs/evaluations/')
        and path.endswith('.md'))


def select_suite(event_name, labels, paths):
    labels = {label.casefold() for label in labels}
    if event_name != 'pull_request':
        return 'full', 'Main and manual validation run the full browser suite'
    if 'full-browser-checks' in labels:
        return 'full', 'Explicit full-browser-checks label'
    if paths is None:
        return 'full', 'Changed paths could not be established'
    paths = [path for path in paths if not documentation(path)]
    if not paths:
        return 'skip', 'Documentation only; no executable inputs changed'
    if focused := focused_checks(paths):
        return focused[1], 'Reviewed component leaf changes; native consumers and shared contract tests'
    # Extra paths can invalidate native focus without removing the browser
    # obligation of a changed component.
    if any(suite == 'full' and not owned.isdisjoint(paths)
           for owned, _, suite in FOCUSED_COMPONENTS):
        return 'full', 'A changed component requires full browser coverage'
    if any(path in BROWSER_FILES or path.startswith(BROWSER_PREFIXES) for path in paths):
        return 'full', 'Browser tests, shared harness or coverage configuration changed'
    if any(path in PRODUCT_FILES or path.startswith(PRODUCT_PREFIXES) for path in paths):
        return 'full', 'Application, frontend, configuration or dependency inputs changed'
    if any(path not in FAST_FILES and not path.startswith(FAST_PREFIXES)
           and not (path.startswith('src/') and path.endswith('.py')) for path in paths):
        return 'full', 'Unclassified paths require full browser coverage'
    return 'smoke', 'Backend Python, tests or tooling only: native checks and critical browser journeys'


def select_checks(event_name, labels, paths):
    suite, reason = select_suite(event_name, labels, paths)
    # Unknown inputs and explicit full requests must never look like docs-only
    # or frontend-only changes. These decisions govern whole executable layers.
    full = event_name != 'pull_request' or paths is None or any(
        label.casefold() == 'full-browser-checks' for label in labels)
    executable = [] if paths is None else [path for path in paths if not documentation(path)]
    backend = full or any(not path.startswith('frontend/') for path in executable)
    focused = focused_checks(executable) if not full else None
    modules = focused[0] if focused else []
    return {'backend': backend, 'frontend': suite != 'skip', 'suite': suite,
            'browser_shards': '[1,2]' if suite == 'full' else '[1]',
            'backend_modules': json.dumps(modules),
            'backend_shards': '[1]' if modules or not backend else '[1,2,3,4]',
            'reason': reason}


def changed_paths(base):
    if not isinstance(base, str) or not re.fullmatch(r'[0-9a-fA-F]{40}', base):
        return None
    try:
        # Include both ends of renames, so moving a product file cannot avoid full coverage.
        result = subprocess.run(['git', 'diff', '--no-renames', '--name-only', '-z',
                                 base + '...HEAD'], capture_output=True, check=True)
        return [path for path in result.stdout.decode('utf-8', errors='surrogateescape').split('\0') if path]
    except (OSError, subprocess.CalledProcessError):
        return None


def main():
    try:
        event = json.loads(Path(os.environ['GITHUB_EVENT_PATH']).read_text())
    except (OSError, KeyError, ValueError):
        event = {}
    name = os.environ.get('GITHUB_EVENT_NAME', '')
    pr = event.get('pull_request', {}) if isinstance(event, dict) else {}
    labels = [label['name'] for label in pr.get('labels', [])
              if isinstance(label, dict) and isinstance(label.get('name'), str)]
    paths = changed_paths(pr.get('base', {}).get('sha')) if name == 'pull_request' else None
    selection = select_checks(name, labels, paths)
    with Path(os.environ['GITHUB_OUTPUT']).open('a') as stream:
        for key, value in selection.items():
            stream.write(f'{key}={str(value).lower() if isinstance(value, bool) else value}\n')
    print(json.dumps(selection, sort_keys=True))
    if summary := os.environ.get('GITHUB_STEP_SUMMARY'):
        with Path(summary).open('a') as stream:
            stream.write(f"Backend: {selection['backend']}. Frontend: {selection['frontend']}. "
                         f"Browser suite: {selection['suite']}. {selection['reason']}.\n")
            stream.write('Backend modules: ' + (selection['backend_modules'] if selection['backend']
                         else 'not selected') + ' ([] means full discovery).\n')


if __name__ == '__main__':
    main()
