# CI gate audit

## Current contract

The executable owners are [the workflow](../.github/workflows/ci.yml),
[change selection](../scripts/browser_ci_scope.py),
[native partitions](../scripts/run_backend_shard.py) and
[the critical browser manifest](../frontend/browser-smoke.json).
Use their discovered identities rather than copying a transient suite count.
The advertising component profile was removed with PR #160.

Ready pull requests validate on update. Draft updates start no jobs; marking a
PR ready starts validation and converting it to draft cancels the active run.
Main pushes and ordinary manual dispatch run both complete layers. Manual
`mutations` dispatch runs only the mutation audit. Superseded automatic runs
are cancelled; manual audits have their own concurrency group. Python 3.14
is the checked version. These settings do not establish public pilot readiness.

| Changed inputs on a ready PR | Native checks | Browser checks |
| --- | --- | --- |
| Root README/AGENTS and Markdown in `docs/`, excluding `docs/evaluations/` | No native runner | None |
| Frontend only | No native runner | Full build/types/formatting and browser portfolio |
| CI workflow, selector, shard runner or their tests only | Whole CI-tool and architecture modules in one partition | Full |
| Backend Python, tests or tooling | Complete native suite in four partitions | Critical manifest |
| Frontend/configuration/dependencies, browser harness, CI tools mixed with other executable inputs, or unclassified inputs | Complete native suite when non-frontend inputs are present | Full |
| Main, manual full validation, explicit `full-browser-checks` or unavailable diff | Complete native suite in four partitions | Full |

The selector reads the complete Git diff, including both ends of renames.
Adding a shared path cannot downgrade a CI-tool change's full-browser obligation.
Unknown/evidence files fail toward broader coverage. Label edits alone do not
start a run; `full-browser-checks` applies on the next update/reopen.
`skip-browser-checks` is retired. There is no advertising leaf exemption.

Architecture runs in the scope job when native checks are selected. The CI
selection contract runs when either executable layer is selected, before workers.
Native grouping follows the shard runner: most modules stay intact; explicitly
measured classes may split by case with isolated fixtures and setup cost charged
per worker. Discovery checks retain every test identity exactly once. The critical
manifest runs once; full browsers use two disjoint partitions whose discovery
is checked against the complete catalogue. Discovery alone is not execution.
The selected native/browser matrices fail fast, so a failed run proves only its
reported partial execution. Local `make test` retains complete diagnostics.
The final `CI` job accepts only successful selected layers and explicit expected
skips. Backend/browser jobs have 20-minute limits; mutation jobs have 30 minutes.

## Local verification and cost discipline

`make test` and `make arch-check` remain the native gates. `make interface-check`
checks browser catalogue identities and both complete partition inventories before
running the full browser portfolio by default; `BROWSER_SUITE=smoke` explicitly
selects the critical contract. This preflight matches the CI coverage check, so
renaming a selected test without updating the manifest fails locally as well.
`make boundary-check` retains attributable offline recovery evidence for integrated recovery/architecture changes. `make journey-check`
rehearses the offline product journey with its own browser/native oracles.
Inspect command bodies before invoking remote conformance or packaging tools;
none of these checks authorizes deployment or external effects.

Keep tests that detect distinct scope, approval, timing, rollback, uncertainty
and restart failures. Similar native/browser scenarios protect different readers
and commit boundaries. Reduce repeated setup only with isolated stores and
preserved oracles. Timings, class-fixture costs and partition estimates belong
in [CI performance evidence](ci-performance.md); they are not current coverage
counts, universal latency claims or an instruction to delete slow safeguards.
Live model quality and real delivery require separate executed evidence.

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
