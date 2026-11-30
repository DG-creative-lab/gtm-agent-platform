# CI gate audit

## Current cadence, 30 November 2026

CI validates ready pull requests once per update. Draft updates start no runner
jobs. Marking a PR ready starts validation; converting it back to a draft cancels
an active run. Manual dispatch can validate a branch while it is still a draft.
Main pushes retain the complete integration gate. Superseded automatic PR/main
runs are cancelled; explicit manual audits have a separate concurrency group.
Manual dispatch runs full validation; select `mutations` to run only the mutation
audit. No recurring full-suite schedule is added. Full main validation checks the
combined tree after merge; selected PR checks provide faster feedback before it.
Manual full validation remains available before release or on any branch.
CI uses Python 3.14, the declared project minimum; other versions are not checked.

Billing verification established that this repository is public and uses standard
Ubuntu runners. Their compute is free under [GitHub Actions billing](https://docs.github.com/en/actions/concepts/billing-and-usage).
These changes improve feedback time and conserve runner work. They do not reduce
private-repository compute allowance usage. That distinction is why the current
policy retains full main integration coverage.

| Check | Protection | Current decision |
| --- | --- | --- |
| Backend on Python 3.14 | Domain rules, real scoped SQLite, restarts, replay, approval, final authority, budgets and learning | Use one runner for reviewed component profiles: CI tooling runs its selector/sharding and architecture tests; offline YouTube leaves run their native consumers, HTTP/storage conformance and architecture/CI tests. Other backend, shared and unknown changes run the complete suite in four partitions. Skip for frontend-only and docs-only PRs. |
| Architecture | Module boundaries, public contracts and cycles | Run once in the scope job, before heavy workers are admitted. |
| Mutation catalogue | Whether regressions detect deliberately damaged implementations | Explicit manual audit for approval, isolation, lease or replay changes and before release. Its target regressions still execute in the backend suite. No automatic paid/live-provider checks. |
| Frontend build/types and formatting | Broken client imports, assets, types and inconsistent source | Run with selected interface checks. Skip for documentation-only changes. |
| Browser portfolio | Displayed subjects, exact decisions, reloads and lost responses against the real loopback API | Critical contract for backend-only Python, tests and tooling changes. Full for frontend, config/dependency, browser harness, CI tooling or unclassified changes. No Chromium for reviewed offline YouTube leaf-only or documentation-only changes. |
| Browser catalogue | Smoke membership and complete, disjoint full partitions | Keep with interface checks. Discovery does not prove test execution. |
| Timing and failure evidence | Diagnosis and shard estimates | Retain non-blocking uploads. |
| Integrated evidence bundle | Authoritative history through crashes, rebuilds and replay | Existing backend regressions remain; run `make boundary-check` on demand for integrated recovery or architecture changes. |
| Final `CI` check | No selected job may fail, be cancelled or disappear behind a skip | Run for ready PRs, main pushes and explicit dispatches. Accept skips only when selection explicitly excludes that layer; reject missing/invalid selection. Use this check if branch protection is enabled. |

Documentation exemptions cover root README/AGENTS and Markdown under `docs/`,
except retained evaluation evidence. Unknown files, evidence artifacts and
unavailable diffs select full coverage. Git supplies the complete diff and both
ends of renames, avoiding hosted path-filter limits. Changes to tests and tooling
still execute their backend tests; known browser helpers force full Chromium.

The `full-browser-checks` label forces both complete layers on the next PR update
or reopen. Label edits alone no longer rerun CI or cancel an active check.
`skip-browser-checks` is retired. Automatic selection preserves required browser
coverage for changed client tests and harnesses. Backend Python changes retain
their native enforcement tests and the critical browser contract.
Smoke coverage creates only one interface runner; full coverage creates two.
New pushes cancel superseded runs of the same PR or main branch.
Backend/interface jobs time out after 20 minutes; mutation partitions after 30 minutes.

No application test, assertion or mutation was deleted. Focused profiles use
exact file allowlists in `scripts/browser_ci_scope.py`, with explicit consumer
modules. Successful validation executes every test in selected modules. Any
additional executable path outside the allowlists restores broad selection.
Bootstrap, public interfaces, schema, runtime and HTTP force complete native
coverage with critical browsers. Unclassified inputs force both full layers.
Mixed known profiles take the union of native consumers and the stricter browser decision. Explicit full
validation still overrides all component selection.

The reviewed YouTube profile also owns the private owner-funded demo connector,
funding rules and protocol rehearsal. Changes to these leaves or the existing
measurement leaves select `test_youtube_demo_provider` together with measurement,
decisioning, ranking, HTTP/storage conformance and CI/architecture tests. The
consumer guard tracks these modules and their public exports; a new unselected
consumer still fails preflight. Bootstrap, schema and public-interface changes
retain broad native coverage. Editing the selector or its contract tests retains
the full browser requirement, including when mixed with shared application files.

A component's full-browser requirement survives mixed inputs that invalidate its
focused native profile. For example, changing the backend shard runner together
with HTTP application code requires all four native partitions and both full
browser partitions. Adding another changed path cannot downgrade that CI-tool
requirement to critical browsers.

### Native enforcement and browser integration

The critical contract in `frontend/browser-smoke.json` contains 25 existing
cases. It retains the original 12 journeys and adds stale approval/feedback
subjects, all four open-handoff invalidations, committed acceptance recovery,
missing consent, consent across a changed revision, uncertain paid-call recovery,
exact YouTube and email exports, and recorded-outcome evidence. The browser
catalogue verifies actual discovery against that contract and complete,
non-overlapping full partitions. No test body or assertion is removed.

For backend-only PRs outside the reviewed offline component, all native tests
still execute. In particular `test_workspace` retains real HTTP Host/token/Origin
and credential checks; `test_reviews` retains scope, expiry, tampering and atomic
acceptance; `test_sequence_reviews` retains reviewer generation, source/evidence
expiry and commit rollback; and `test_sequence_journeys` retains independent
account stops, uncertain-call accounting, replay and restart behavior.

Native and browser assertions can share a business outcome while protecting
different boundaries. The long sequence completion/reply browser journeys and
full desktop/mobile journeys still verify unique UI wiring. They run for client
or harness changes, on main and on explicit full validation. Backend-only PRs
defer those wider UI scenarios, while retaining their native authority checks
and critical UI binding/recovery checks. This is a cadence reduction, not a claim
that Python proves every browser interaction. See [timing evidence](ci-performance.md).

The continuous-preparation progress test holds its fake provider until the
browser observes the running step. It then releases copy generation and waits
for real SQLite preparation to finish. This replaces a transient timing
assumption; no approval, consent, call-count or duplicate-effect assertion is
removed. Its bounded completion wait is not a product latency guarantee.

The offline YouTube profile covers internal recommendation, allocation, ranking
evaluation and generated-sample measurement leaves. These are separately composed
and are not installed in workspace/chat workers. It retains core YouTube flow,
workspace HTTP, real local/remote-wire storage, source-frozen ranking, measurement,
architecture and CI tests. An independent consumer check flags new native imports,
factory wiring, internal capability attributes, literal lookups and browser references
outside the selected boundary. This is a bounded direct-reference audit, not
arbitrary dynamic dependency analysis. New exposure requires reviewing the map;
unsupported reflection must not be used to bypass the architecture contract.

The consumer check also runs in the existing scope job before worker admission.
A failure there prevents both heavy matrices from starting. It remains in the
native suite for direct local execution; no additional runner job is introduced.
One focused native runner replaces four runners and avoids repeated fixtures.
CI stops a native runner at its first failure and cancels sibling native jobs;
browser commands stop on the first failure and cancel sibling browser jobs.
Independent native and browser matrices can still overlap until their own result
fails. Local `make test` retains complete diagnostics, and explicit mutation audits
retain their full diagnostic portfolio. See [measured cost](ci-performance.md) and the
[invariant ledger](validation.md). Live model quality and real delivery remain
separate, opt-in verification.

Main has no classic branch protection or repository rulesets as inspected on
29 November 2026. This change does not enable them or alter account budgets.

## Historical decisions

The following dated records describe earlier policies and measurements. They do
not override the current cadence above.

## MVP refinement, 23 November 2026

The user authorized another leaner pass for MVP iteration. Every backend case
still runs on PRs. Only browser cadence changes: the 11-case smoke contract is
required on routine PRs, while full coverage is selected automatically for product
UI, HTTP, persistence, runtime, composition, recovery and configuration changes,
and for unknown changes. Full browser coverage remains mandatory on main.
The deliberate `full-browser-checks` label can request it elsewhere. The existing
skip label remains available; full wins if both labels are present. This keeps
product integration regressions before merge on affected changes and retains the
wider browser portfolio after every merge, without repeating all 118 cases on
routine domain, CI, test-harness or documentation PRs.

A browser-test-only change must execute its changed tests before merge. Changes
under `frontend/tests/` or `frontend/scripts/`, shared browser configuration and
known Python browser fixtures therefore force full coverage. The skip label cannot
override these changes or unavailable change information. Other unrelated PRs
retain the smoke/skip policy. Discovery alone is not execution evidence.

Build/type, formatting and catalogue verification run once on routine PRs;
architecture remains mandatory. Timing/browser evidence upload failures no longer
block successful correctness checks. Mutation audit cadence is unchanged.
The current implementation and limits are in [ci-performance.md](ci-performance.md).
Earlier cadence descriptions below are historical.

## Current browser opt-out, 22 November 2026

The user authorized an explicit PR opt-out for Chromium. The label
`skip-browser-checks` controls only browser installation, execution and evidence
upload. Frontend build/type checks and formatting remain, along with all backend
and architecture checks. Label addition/removal triggers the workflow again.
Main pushes always run the full browser portfolio. Manual mutation-audit dispatch
keeps its existing meaning. A skipped browser suite is not a passing browser
verification; each opted-out interface job records that distinction in its summary.
This CI optimization is verified with the browser suite enabled.

Current partition costs and the preserved-test inventory are recorded in
[ci-performance.md](ci-performance.md). Earlier measurements below are historical.

## Cost and shard estimates

The initial #93 proposal added a separate per-PR evidence job, repeated the
architecture gate and reran eight backend regression tests. A local run of that
six-case corpus took 34.37 seconds and retained 18 MB of uncompressed evidence.
This was not a GitHub Actions duration or compressed artifact measurement. The
revised CI runs the architecture gate once and the combined recovery journey in
the existing backend suite. The remaining five-case evidence command is on demand;
one local run took 26.34 seconds and retained 18 MB uncompressed. These single
local measurements do not establish GitHub Actions duration or critical-path
impact. Its cost is not added to every PR. No incremental mutation comparison against
the complete backend suite has established that the other evidence scenarios
need a separate per-PR job.

In [PR 87's successful run](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/43738876446),
the slowest backend jobs were 17m15s on 3.11, 12m37s on 3.12, 12m25s on 3.13
and 14m55s on 3.14. Removing 3.11 alone would have left a 14m55s bottleneck.
The 3.12 case timings totalled 1,472 seconds; 37 sequence and sequence-review
cases accounted for about 505 seconds. Those cases exercise expiry, stops,
restart and final authority, but repeatedly reconstruct material.

Shard weights use median module case plus class-setup durations across 3.12,
3.13 and 3.14 from that run. The 20 largest measured weights are retained;
other modules use the per-case fallback. Applying the new allocation to the
recorded costs gives estimated maximum shards of 752s, 722s and 707s
respectively. These are projections, not new CI measurements. The full timing
artifacts were uploaded by that run with a 14-day retention; their expiry limits
independent reproduction. Refresh weights from current artifacts when needed.
Discovery and the CI-tool regression ensure both shards cover the discovered
suite, independent of the weights.

## Mutation evidence

The harness rejects loader, fixture, cleanup and unexpected test-body or subtest
errors. A detection requires an assertion failure with no errors or skips. The
first strict run exposed 48 previously credited experiments. The affected tests
now state expected error contracts, required fields, successful recovery or lock
release at the relevant call. A lock fixture was isolated so the mutation reaches
the lock boundary instead of crashing setup. All 48 were individually rerun;
the subsequent full CI run detected all 511 declared variants.

Some assertions check that a specific wrong error is not returned. They establish
an API or recovery contract; they do not establish that an unauthorized effect
occurred. The wrong-proposal approval probe isolates the binding guard and must fail its
assertion when that guard is removed; separate real SQLite checks retain the
full acceptance path. The unknown-permission case reaches the readiness
assertions before the missing-permission case. Recipient-target and review-order
mutations now reach explicit subject and review-provenance assertions. The
control-arm mutation instead
causes a preparation error, so its detection proves that valid controls must
prepare successfully, not that a control was dispatched. A mutation score
cannot substitute for reviewing behavioral oracles and final authority checks.

Further work should reduce repeated material reconstruction and move pure rules
out of full workflow fixtures, preserving fresh evidence and authority checks at
commit. Add compatibility coverage only when a product or deployment need is
identified.


## MVP gate cadence and Aion comparison, 17 November 2026

The full mutation catalogue duplicated selected backend executions 512 times
per routine CI run, each in a fresh interpreter and temporary source copy.
This assesses test strength; it does not add 512 distinct application scenarios.
The ordinary backend suite already runs the target regression tests. Full
mutation checking now runs only on explicit `workflow_dispatch`; that invocation
runs the four mutation partitions without also repeating backend/browser jobs.
Normal pull requests and main pushes run the four backend and two browser jobs.
Application authority checks, all regression cases and the full catalogue remain.

Run a full audit explicitly for changes to approval, scope isolation, leases or
replay behavior, or before a release. For a pull request, dispatch the audit on
its head branch, not the base branch. Replace the placeholders with the PR number
and its head branch:

```sh
gh pr view <PR_NUMBER> --repo DG-creative-lab/direct-acquisition-agent --json headRefName,headRefOid
gh workflow run ci.yml --repo DG-creative-lab/direct-acquisition-agent --ref <PR_HEAD_BRANCH>
```

After the run completes, compare its `headSha` with the PR's current `headRefOid`:

```sh
gh run view <AUDIT_RUN_ID> --repo DG-creative-lab/direct-acquisition-agent --json headSha,status,conclusion,url
gh pr view <PR_NUMBER> --repo DG-creative-lab/direct-acquisition-agent --json headRefOid
```

The audit is current only when the run succeeded and those commit IDs match.
If the branch changes during or after the audit, run it again on the new head.
For an audit of the already merged release, use `--ref main` and verify the run
against the intended main commit instead.

The successful main run [44033513092](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/44033513092)
used 50m04s of summed runner job time: backend 19m50s, mutation 19m40s and
browser 10m34s. The job window was 6m34s. Moving the mutation audit changes
routine compute cadence, not the runtime authority contract. It removes that
19m40s component from routine runs; the remaining backend/browser work still
needs execution improvements. Summed job time is a compute proxy, not measured
CPU use or a billed charge; GitHub's usage endpoint reported zero billable time.

Aion's inspected workflow runs Python/API tests, lint/architecture checks,
Docker validation and vulnerability scanning; its inspected runs also include
access-contract/composition checks. It does not run this mutation catalogue or
Playwright browser suites. The latest inspected [Aion run](https://github.com/DG-creative-lab/agentic-auth/actions/runs/44036682897)
passed 1,504 tests, versus 1,033 backend tests here. Its summed job time was
11m42s and its test job took 8m41s; the preceding test job took 8m01s.
Those latest wall times are not faster than this app, but Aion uses substantially
less aggregate runner time. Its test portfolio includes many in-memory use-case
tests and session-scoped database fixtures; this app puts many permutations
through complete real-SQLite workflows, including process restart and final
commit checks. Test counts alone therefore do not describe the workload.

The additional browser workload here is 108 cases (49 and 59), exercising real
loopback API workflows. Keep exact displayed-subject, consent, lost-response,
reload and HTTP-boundary regressions. Further browser reductions need a mapping
from each candidate case to retained protection; no browser cases are removed
in this change. Build/type checks and the cheap architecture scan remain useful
PR checks. Formatting is optional policy and is not the main source of delay.
