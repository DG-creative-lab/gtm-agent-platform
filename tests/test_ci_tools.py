"""CI sharding must retain coverage and mutation kills must reach a test assertion."""

import ast
import io
import re
from contextlib import redirect_stdout, redirect_stderr
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from scripts.browser_ci_scope import changed_paths, select_checks, select_suite
from scripts.check_failure_mutations import CASES, partition
from scripts.check_architecture import module_name, references
from scripts.run_backend_shard import CASE_SPLIT_CLASSES, TimingResult, cases, select_modules, split_suite
from scripts.run_backend_shard import main as run_backend


class CIToolTests(unittest.TestCase):
    def test_mutation_partition_covers_catalogue_exactly_once(self):
        groups = partition(CASES, 4)
        self.assertTrue(all(groups))
        self.assertCountEqual([case[0] for group in groups for case in group],
                              [case[0] for case in CASES])
        self.assertEqual(len({case[0] for case in CASES}), len(CASES))

    def test_backend_shards_preserve_discovery(self):
        loader = unittest.TestLoader()
        discovered = loader.discover('tests')
        self.assertFalse(loader.errors, loader.errors)
        expected = [test.id() for test in cases(discovered)]
        for shards in (1, 2, 4):
            with self.subTest(shards=shards):
                groups, _ = split_suite(discovered, shards)
                self.assertEqual(len(groups), shards)
                self.assertTrue(all(group.countTestCases() for group in groups))
                self.assertCountEqual([test.id() for group in groups for test in cases(group)], expected)
                owners = {}
                class_owners = {}
                split_owners = set()
                for index, group in enumerate(groups):
                    order = []
                    for test in cases(group):
                        module = type(test).__module__
                        name = f'{module}.{type(test).__qualname__}'
                        order.append(name)
                        if name in CASE_SPLIT_CLASSES:
                            split_owners.add(index)
                        else:
                            self.assertEqual(class_owners.setdefault(name, index), index, name)
                        if module != 'test_sequence_journeys':
                            self.assertEqual(owners.setdefault(module, index), index, module)
                    # A runner must never leave a class and enter it again,
                    # which would reconstruct and tear down its template twice.
                    runs = [name for pos, name in enumerate(order) if pos == 0 or name != order[pos - 1]]
                    self.assertEqual(len(runs), len(set(runs)))
                if shards > 1:
                    self.assertGreater(len(split_owners), 1)

    def test_case_partition_charges_one_fixture_setup_per_runner(self):
        sample = type('Examples', (unittest.TestCase,), {
            '__module__': 'weighted_fixture',
            'test_a': lambda self: None, 'test_b': lambda self: None, 'test_c': lambda self: None,
        })
        examples = [sample(name) for name in ('test_a', 'test_b', 'test_c')]
        name = 'weighted_fixture.Examples'
        with patch.dict('scripts.run_backend_shard.CASE_SPLIT_CLASSES', {name: 5.0}, clear=True), \
             patch.dict('scripts.run_backend_shard.CASE_SECONDS', {test.id(): 10.0 for test in examples}, clear=True):
            groups, weights = split_suite(unittest.TestSuite([unittest.TestSuite(examples)]), 2)
        self.assertEqual(sum(weights), 40.0)  # Three 10s cases and two 5s class setups.
        self.assertTrue(all(group.countTestCases() for group in groups))
        self.assertCountEqual([test.id() for group in groups for test in cases(group)],
                              [test.id() for test in examples])

    def test_browser_scope_keeps_full_coverage_for_client_harness_and_unknown_changes(self):
        # This contract is independent of the selector's own path lists: deleting
        # an important path there must not silently delete its expected coverage.
        browser_changes = (
            'frontend/tests/new-regression.spec.mjs',
            'frontend/tests/offline-journey.spec.mjs',
            'frontend/tests/fixtures/shared.mjs',
            'frontend/scripts/offline-journey.mjs',
            'frontend/playwright.config.ts', 'frontend/browser-smoke.json',
            'scripts/browser_ci_scope.py', 'scripts/offline_journey_fixture.py',
            '.github/workflows/ci.yml',
            'tests/test_preparations.py', 'tests/test_conversations.py',
            'tests/test_conversation_actions.py', 'tests/test_conversational_copy_revision.py',
            'tests/test_copy_revisions.py', 'tests/test_model_copy.py',
            'tests/test_external_outcomes.py', 'tests/test_intake_planning.py',
            'tests/prepared_workspace_fixture.py',
            'tests/browser_workspace.py',
        )
        for path in browser_changes + (
            'frontend/src/App.tsx', 'frontend/src/brand/tokens.css', 'frontend/public/logo.svg',
            'frontend/index.html', 'frontend/package.json', 'frontend/pnpm-lock.yaml',
            'frontend/vite.config.ts', 'frontend/tsconfig.json', 'config/product.json',
            'src/acquisition/unclassified.json', 'pyproject.toml',
        ):
            with self.subTest(path=path):
                self.assertEqual(select_suite('pull_request', [], [path])[0], 'full')
        self.assertEqual(select_suite('pull_request', [], None)[0], 'full')
        self.assertEqual(select_suite('pull_request', ['skip-browser-checks'], None)[0], 'full')
        for path in browser_changes:
            with self.subTest(path=path, label='existing skip label'):
                self.assertEqual(select_suite('pull_request', ['skip-browser-checks'], [path])[0], 'full')
        self.assertEqual(select_suite('pull_request', [], ['README.md', browser_changes[0]])[0], 'full')
        self.assertIsNone(changed_paths('not-a-commit'))
        self.assertEqual(select_suite('pull_request', [], ['README.md', 'tests/test_ci_tools.py'])[0], 'full')
        self.assertEqual(select_suite('push', ['skip-browser-checks'], ['README.md'])[0], 'full')
        self.assertEqual(select_suite('pull_request', ['skip-browser-checks'], ['frontend/src/App.tsx'])[0], 'full')
        self.assertEqual(select_suite('pull_request', ['skip-browser-checks', 'FULL-BROWSER-CHECKS'], [])[0], 'full')

    def test_ci_layers_skip_only_independent_inputs(self):
        # Expected layers come from their runtime inputs, not selector constants.
        scenarios = [
            (['README.md', 'docs/architecture.md'], False, False, 'skip'),
            ([], False, False, 'skip'),
            (['frontend/src/App.tsx'], False, True, 'full'),
            (['frontend/tests/new.spec.mjs', 'docs/workspace.md'], False, True, 'full'),
            (['frontend/package.json', 'frontend/pnpm-lock.yaml'], False, True, 'full'),
            (['tests/test_reviews.py'], True, True, 'smoke'),
            (['tests/browser_workspace.py'], True, True, 'full'),
            (['scripts/run_backend_shard.py'], True, True, 'full'),
            (['src/acquisition/youtube/measurement.py'], True, False, 'skip'),
            (['src/acquisition/workflows/youtube_ranking.py'], True, False, 'skip'),
            (['tests/test_youtube_model_ranking.py'], True, False, 'skip'),
            (['config/youtube-contextual-benchmark-v2.json'], True, False, 'skip'),
            (['src/acquisition/youtube/measurement.py', 'src/acquisition/bootstrap.py'], True, True, 'smoke'),
            (['src/acquisition/youtube/measurement.py', 'frontend/src/App.tsx'], True, True, 'full'),
            (['src/acquisition/reviews/domain.py'], True, True, 'smoke'),
            (['config/editorial-v3.json'], True, True, 'full'),
            (['README.md', 'frontend/src/App.tsx', 'src/acquisition/bootstrap.py'], True, True, 'full'),
            (['.github/workflows/ci.yml'], True, True, 'full'),
            (['scripts/browser_ci_scope.py'], True, True, 'full'),
            (['docs/evaluations/retained.json'], True, True, 'full'),
            (['docs/evaluations/retained.md'], True, True, 'full'),
            (['docs/new-harness.py'], True, True, 'full'),
            (['new-build-input.toml'], True, True, 'full'),
            (['api/preparation.py'], True, True, 'full'),
            (None, True, True, 'full'),
        ]
        for paths, backend, frontend, suite in scenarios:
            with self.subTest(paths=paths):
                selected = select_checks('pull_request', [], paths)
                self.assertEqual((selected['backend'], selected['frontend'], selected['suite']),
                                 (backend, frontend, suite))
                self.assertEqual(json.loads(selected['browser_shards']),
                                 [1, 2] if suite == 'full' else [1])
        # These are real enforcement points, not a list imported from the selector.
        # Backend-only reductions must keep complete native discovery, including
        # transport guards, commit-time authority, isolation and restart tests.
        for path in (
            'src/acquisition/adapters/http/workspace_server.py',
            'src/acquisition/adapters/sqlite/tasks.py', 'src/acquisition/adapters/turso/transport.py',
            'src/acquisition/application/workspace/service.py', 'src/acquisition/runtime/service.py',
            'src/acquisition/workflows/sequence_journeys.py', 'src/acquisition/bootstrap.py',
            'src/acquisition/entrypoints/workspace.py', 'src/acquisition/workspace_server.py',
            'src/acquisition/conversations/checkpoint_recovery.py',
            'src/acquisition/campaigns/domain.py', 'src/acquisition/reviews/domain.py',
            'src/acquisition/youtube/domain.py', 'src/acquisition/youtube/__init__.py',
            'src/acquisition/new_boundary.py',
        ):
            with self.subTest(authority_path=path):
                selected = select_checks('pull_request', [], [path, 'docs/workspace.md'])
                self.assertEqual((selected['backend'], selected['frontend'], selected['suite']),
                                 (True, True, 'smoke'))
                self.assertEqual(json.loads(selected['backend_modules']), [])
                self.assertEqual(json.loads(selected['backend_shards']), [1, 2, 3, 4])
                self.assertEqual(json.loads(selected['browser_shards']), [1])
                for wider in ('frontend/src/App.tsx', 'frontend/tests/new.spec.mjs',
                              'tests/browser_workspace.py', 'config/editorial-v3.json',
                              'pyproject.toml', 'new-build-input.toml'):
                    with self.subTest(wider=wider):
                        self.assertEqual(select_checks('pull_request', [], [path, wider])['suite'], 'full')
        for event, labels in [('workflow_dispatch', []), ('pull_request', ['FULL-BROWSER-CHECKS'])]:
            with self.subTest(event=event, labels=labels):
                selected = select_checks(event, labels, ['README.md'])
                self.assertTrue(selected['backend'])
                self.assertTrue(selected['frontend'])
                self.assertEqual(selected['suite'], 'full')

    def test_focused_components_bind_consumers_and_shared_changes_force_full(self):
        expected = {'test_youtube_measurement', 'test_youtube_demo_provider', 'test_youtube_contextual',
                    'test_youtube_model_ranking', 'test_youtube_decision_contract',
                    'test_youtube_flow', 'test_workspace_youtube', 'test_turso_storage',
                    'test_architecture', 'test_ci_tools'}
        for path in ('src/acquisition/youtube/measurement.py',
                     'src/acquisition/youtube/decisioning.py',
                     'src/acquisition/adapters/sqlite/youtube_measurement.py',
                     'scripts/rehearse_youtube_measurement.py',
                     'src/acquisition/youtube/demo_admission.py',
                     'src/acquisition/adapters/elevenlabs_demo.py',
                     'src/acquisition/adapters/local_demo_funding.py',
                     'scripts/rehearse_youtube_demo_provider.py',
                     'tests/test_youtube_demo_provider.py'):
            with self.subTest(path=path):
                selected = select_checks('pull_request', [], [path, 'docs/product.md'])
                self.assertEqual(set(json.loads(selected['backend_modules'])), expected)
                self.assertEqual(json.loads(selected['backend_shards']), [1])
                self.assertFalse(selected['frontend'])
                for shared in ('src/acquisition/bootstrap.py', 'src/acquisition/youtube/__init__.py',
                               'src/acquisition/adapters/sqlite/database.py',
                               'src/acquisition/entrypoints/workspace.py',
                               'src/acquisition/youtube/new_boundary.py'):
                    full = select_checks('pull_request', [], [path, shared])
                    self.assertEqual(json.loads(full['backend_modules']), [])
                    self.assertEqual(json.loads(full['backend_shards']), [1, 2, 3, 4])
                    self.assertEqual(full['suite'], 'smoke')
        ci = select_checks('pull_request', [], ['.github/workflows/ci.yml'])
        self.assertEqual(set(json.loads(ci['backend_modules'])), {'test_architecture', 'test_ci_tools'})
        self.assertEqual(ci['suite'], 'full')
        # A full-browser obligation survives fallback from focused native tests.
        # These required inputs are independent of the selector's component map.
        for ci_path in ('.github/workflows/ci.yml', 'scripts/browser_ci_scope.py',
                        'scripts/run_backend_shard.py', 'tests/test_ci_tools.py'):
            for shared in ('src/acquisition/adapters/http/workspace_server.py',
                           'src/acquisition/bootstrap.py', 'tests/test_reviews.py'):
                for paths in ([ci_path, shared], [shared, ci_path, 'docs/workspace.md']):
                    with self.subTest(ci_path=ci_path, paths=paths):
                        mixed = select_checks('pull_request', [], paths)
                        self.assertTrue(mixed['backend'])
                        self.assertTrue(mixed['frontend'])
                        self.assertEqual(json.loads(mixed['backend_modules']), [])
                        self.assertEqual(json.loads(mixed['backend_shards']), [1, 2, 3, 4])
                        self.assertEqual(mixed['suite'], 'full')
                        self.assertEqual(json.loads(mixed['browser_shards']), [1, 2])
        for event, labels in [('workflow_dispatch', []), ('push', []),
                              ('pull_request', ['full-browser-checks'])]:
            full = select_checks(event, labels, ['src/acquisition/youtube/measurement.py'])
            self.assertEqual(json.loads(full['backend_modules']), [])
            self.assertEqual(full['suite'], 'full')

    def test_offline_component_does_not_gain_unselected_consumers(self):
        root = Path(__file__).resolve().parents[1]
        private = {'acquisition.youtube.' + name for name in (
            'measurement', 'measurement_application', 'measurement_ports', 'demo_admission',
            'decisioning', 'recommendations', 'ranking')}
        private.update({'acquisition.adapters.sqlite.youtube_measurement',
                        'acquisition.adapters.demo_task_fixture',
                        'acquisition.adapters.elevenlabs_demo',
                        'acquisition.adapters.local_demo_funding',
                        'acquisition.adapters.youtube_decision_inputs',
                        'acquisition.workflows.youtube_ranking'})
        private.update({'scripts.' + name for name in (
            'rehearse_youtube_measurement', 'rehearse_youtube_demo_provider', 'evaluate_youtube_contextual',
            'evaluate_youtube_model_ranking', 'youtube_contextual_fixture',
            'check_youtube_decision_contract')})
        factories = {'build_youtube_measurement', 'build_youtube_recommendations',
                     'build_youtube_ranking_evaluation'}
        exports = {ref.symbol for ref in references(ast.parse(
            (root / 'src/acquisition/youtube/__init__.py').read_text()), 'acquisition.youtube', True)
                   if ref.module in private}
        targets = private | {'acquisition.youtube.' + name for name in exports}
        targets.update('acquisition.bootstrap.' + name for name in factories)
        test_helpers = {'test_youtube_measurement', 'test_youtube_demo_provider', 'test_youtube_contextual',
                        'test_youtube_model_ranking', 'test_youtube_decision_contract'}
        targets.update(test_helpers)
        allowed = private | {'acquisition.youtube', 'test_architecture', 'test_ci_tools',
                             'test_turso_storage', 'test_workspace_youtube', 'test_youtube_flow',
                             'test_youtube_measurement', 'test_youtube_demo_provider', 'test_youtube_contextual',
                             'test_youtube_model_ranking', 'test_youtube_decision_contract'}
        violations = []
        for directory in ('src', 'scripts', 'tests'):
            for path in (root / directory).rglob('*.py'):
                module = module_name(path.relative_to(root / 'src' if directory == 'src' else root))
                if directory == 'tests':
                    module = path.stem
                if module in allowed:
                    continue
                tree = ast.parse(path.read_text())
                if module == 'acquisition.bootstrap':
                    tree.body = [node for node in tree.body if not (
                        isinstance(node, ast.FunctionDef) and node.name in factories)]
                for ref in references(tree, module, path.name == '__init__.py'):
                    target = ref.module + ('.' + ref.symbol if ref.symbol else '')
                    if any(target == owner or target.startswith(owner + '.') for owner in targets) or (
                            ref.module == 'acquisition.youtube' and ref.symbol == '*'):
                        violations.append((module, ref.line, target))
                # Catch calls through a module import and direct bootstrap wiring,
                # including aliases whose attribute still names the private API.
                for node in ast.walk(tree):
                    if isinstance(node, ast.Attribute) and node.attr in exports | factories:
                        violations.append((module, node.lineno, node.attr))
                    if isinstance(node, ast.Name) and node.id in factories:
                        violations.append((module, node.lineno, node.id))
                    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                            and node.func.id == 'getattr' and len(node.args) > 1
                            and isinstance(node.args[1], ast.Constant)
                            and isinstance(node.args[1].value, str)
                            and node.args[1].value in exports | factories):
                        violations.append((module, node.lineno, node.args[1].value))
        pattern = re.compile(r'\b(?:' + '|'.join(
            re.escape(name) for name in exports | factories | test_helpers) + r')\b')
        for directory in ('src', 'tests', 'scripts'):
            for path in (root / 'frontend' / directory).rglob('*'):
                if path.suffix in {'.ts', '.tsx', '.mjs'} and pattern.search(path.read_text()):
                    violations.append((str(path.relative_to(root)), 'browser consumer'))
        self.assertEqual(violations, [], 'Review the component test map before adding consumers')

    def test_backend_module_filter_preserves_all_selected_cases_and_rejects_missing_inputs(self):
        loader = unittest.TestLoader()
        discovered = loader.discover('tests')
        self.assertFalse(loader.errors, loader.errors)
        all_ids = [test.id() for test in cases(discovered)]
        self.assertCountEqual([test.id() for test in cases(select_modules(discovered, []))], all_ids)
        selected = select_modules(discovered, ['test_architecture', 'test_ci_tools'])
        expected = [test.id() for test in cases(discovered)
                    if type(test).__module__ in {'test_architecture', 'test_ci_tools'}]
        for shards in (1, 2, 4):
            groups, _ = split_suite(selected, shards)
            self.assertCountEqual([test.id() for group in groups for test in cases(group)], expected)
        for invalid in (None, {}, ['test_missing'], ['acquisition.runtime'],
                        ['test_ci_tools', 'test_ci_tools'], ['test_ci_tools', []]):
            with self.subTest(modules=invalid), self.assertRaises(ValueError):
                select_modules(discovered, invalid)

    def test_ci_backend_stops_at_first_failure_while_local_diagnostics_continue(self):
        for ci, expected in [('true', ['failed']), ('false', ['failed', 'later'])]:
            seen = []
            class Examples(unittest.TestCase):
                def test_a(self):
                    seen.append('failed')
                    self.fail('Deliberate runner fault')
                def test_b(self):
                    seen.append('later')
            loader = unittest.TestLoader()
            loader.discover = lambda _: unittest.TestSuite([unittest.TestSuite([
                Examples('test_a'), Examples('test_b')])])
            with patch('scripts.run_backend_shard.unittest.TestLoader', return_value=loader), \
                 patch('sys.argv', ['runner', '1', '--shards', '1']), \
                 patch.dict(os.environ, {'CI': ci, 'BACKEND_MODULES': '[]', 'BACKEND_TIMINGS': ''}), \
                 redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(run_backend(), 1)
            self.assertEqual(seen, expected)

    def test_browser_scope_cli_falls_back_to_full_for_missing_event(self):
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'output'
            subprocess.run([sys.executable, str(root / 'scripts/browser_ci_scope.py')],
                env=dict(os.environ, GITHUB_EVENT_NAME='pull_request',
                         GITHUB_EVENT_PATH=str(Path(directory) / 'missing'), GITHUB_OUTPUT=str(output)),
                check=True, capture_output=True, text=True)
            self.assertIn('suite=full\n', output.read_text())
            self.assertIn('backend=true\n', output.read_text())
            self.assertIn('frontend=true\n', output.read_text())

    def test_product_rename_cannot_hide_the_old_path_from_browser_scope(self):
        script_root = Path(__file__).resolve().parents[1]
        for original in ('frontend/src/example.ts', 'frontend/tests/regression.spec.mjs',
                         'src/acquisition/example.py'):
            with self.subTest(original=original), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                def git(*args):
                    return subprocess.check_output(['git', '-C', directory, *args], stderr=subprocess.DEVNULL, text=True).strip()
                git('init')
                product = root / original
                product.parent.mkdir(parents=True)
                product.write_text('export const example = true;\n')
                git('add', '.')
                git('-c', 'user.name=CI fixture', '-c', 'user.email=ci@example.invalid', 'commit', '-m', 'Initial fixture')
                base = git('rev-parse', 'HEAD')
                moved = root / 'docs/moved-example.md'
                moved.parent.mkdir()
                product.rename(moved)
                git('add', '-A')
                git('-c', 'user.name=CI fixture', '-c', 'user.email=ci@example.invalid', 'commit', '-m', 'Move fixture')
                code = 'from scripts.browser_ci_scope import changed_paths; import json; print(json.dumps(changed_paths("' + base + '")))'
                result = subprocess.check_output([sys.executable, '-c', code], cwd=root,
                    env=dict(os.environ, PYTHONPATH=str(script_root)), text=True)
                paths = json.loads(result)
                self.assertIn(original, paths)
                self.assertIn('docs/moved-example.md', paths)
                self.assertEqual(select_suite('pull_request', [], paths)[0],
                                 'smoke' if original.startswith('src/') else 'full')
                if original.startswith('src/'):
                    self.assertTrue(select_checks('pull_request', [], paths)['backend'])

    def test_timing_preserves_test_identity_when_fixture_assigns_id(self):
        class UsesSubjectId(unittest.TestCase):
            def setUp(self):
                self.id = 'fixture-subject'

            def runTest(self):
                self.assertEqual(self.id, 'fixture-subject')

        case = UsesSubjectId()
        expected = unittest.TestCase.id(case)
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=TimingResult).run(case)
        self.assertTrue(result.wasSuccessful())
        self.assertEqual([entry['id'] for entry in result.timings], [expected])
        self.assertGreaterEqual(result.timings[0]['seconds'], 0)

    def test_mutation_target_rejects_fixture_and_harness_failures(self):
        root = Path(__file__).resolve().parents[1]
        source = '''import unittest
class Examples(unittest.TestCase):
    def setUp(self):
        if self._testMethodName == "test_setup": raise AssertionError("fixture")
        if self._testMethodName == "test_error": raise RuntimeError("fixture")
    def tearDown(self):
        if self._testMethodName == "test_teardown": raise AssertionError("fixture")
    def test_setup(self): pass
    def test_teardown(self): pass
    def test_error(self): pass
    def test_killed(self): self.fail("behavior")
    def test_body_error(self): raise RuntimeError("behavior")
    def test_subtest_error(self):
        with self.subTest(case=1): raise RuntimeError("behavior")
    def test_survived(self): pass
'''
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'examples.py').write_text(source)
            env = dict(os.environ, PYTHONPATH=os.pathsep.join((str(root), directory)))
            for target, expected in [('test_setup', 1), ('test_teardown', 1), ('test_error', 1),
                                     ('test_killed', 0), ('test_body_error', 1), ('test_subtest_error', 1),
                                     ('test_survived', 1),
                                     ('missing', 1)]:
                with self.subTest(target=target):
                    result = subprocess.run([sys.executable, '-m', 'scripts.mutation_target',
                                             'examples.Examples.' + target],
                                            cwd=root, env=env, capture_output=True, text=True)
                    self.assertEqual(result.returncode, expected, result.stderr)
