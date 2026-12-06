# CI execution cost

This file retains dated measurements and implementation decisions. The current
selection contract is [CI gate audit](ci-gate-audit.md), backed by the workflow,
selector and browser manifest. Earlier counts, advertising profiles, runner
allocations and account observations below describe their named revisions, not
today's supported configuration or an open optimization backlog.

## Backend-only PR browser cost, 30 November 2026

The 30 November policy kept complete native enforcement on ordinary backend changes
and ran the then-current 25-case critical browser contract. Frontend, browser fixtures,
configuration/dependencies, CI selection and unclassified inputs retain full
browsers. Main and explicit full validation retain both complete layers. The
reviewed offline YouTube and docs-only exclusions remain. No application test is
deleted and local `make interface-check` still runs the full browser portfolio.

Existing timing artifacts from successful main run
[46283355564](https://github.com/DG-creative-lab/gtm-agent-platform/actions/runs/46283355564)
identify the expensive obligations:

| Native module | Sum of recorded case times | Retained obligation |
| --- | ---: | --- |
| `test_sequence_journeys` | 311.9 seconds | Account isolation, uncertain work, replay, restarts and one confirmed journey |
| `test_sequence_reviews` | 172.4 seconds | Full readiness basis, evidence/reviewer expiry and atomic authority |
| `test_sequences` | 158.5 seconds | Exact population/arms, bounded effects, stops and uncertain provider results |

These three modules contribute 642.8 seconds of case execution. Their expensive
cases exercise different state/timing failures and remain in ordinary backend
PR validation. They are not redundant merely because browser tests also approve
and simulate a campaign.

The 169 browser cases recorded 802.2 seconds of summed case execution. The 25
retained critical identities accounted for 102.4 seconds of that same run. Thus
the selected case work is 87% smaller for backend-only PRs, and one browser
runner replaces two. This is a replay of recorded costs, not a new hosted result
or a promise of equal savings in total CI: installation, server/class setup,
worker contention and native execution remain. The full interface jobs together
took 15.02 runner-minutes in the baseline.

The 65.8-second sequence completion browser case and 43.4-second synthetic-reply
recovery case remain in full integration. Their native counterparts still check
exact approval, sibling-account isolation and original command identity before
merge. Smaller browser checks retain the displayed sequence target and late
approval isolation. Unique full-journey rendering and task/reply controls are
deferred only when the client and browser harness did not change.

The older tables below describe earlier policies. The current gate and explicit
limits are maintained in [ci-gate-audit.md](ci-gate-audit.md).

## Component and work-in-progress selection, 29 November 2026

Billing scope matters: GitHub confirms this repository is public, and the
workflow uses standard Ubuntu runners. Their compute is free under
[GitHub's billing rules](https://docs.github.com/en/actions/concepts/billing-and-usage).
Runner-time figures here measure work and feedback cost, not depletion of the
private-repository allowance. Full main integration checks are retained.

The second refinement adds two bounded native profiles rather than a general
dependency engine. With the current discovery:

| PR inputs | Native cases/runners | Browser coverage |
| --- | --- | --- |
| Draft, including new pushes | No jobs | None until ready or manual dispatch |
| Docs-only ready PR | No native runner | None |
| Frontend-only ready PR | No native runner | Full |
| Reviewed offline YouTube leaves only | 189 cases, one runner | None |
| CI selector, sharding, workflow or their tests only | 34 cases, one runner | Full |
| Shared, public, schema, runtime, HTTP or unknown inputs | 1,403 cases, four runners | Full |
| Other backend tests/tooling | Full native suite, four runners | Smoke |
| Main push or explicit full validation | 1,403 cases, four runners | Full |

A private YouTube leaf change therefore avoids the postal/sequence campaign
suite and Chromium. A bootstrap/public-interface change in the same PR restores
full validation. This does not infer dependencies from matching filenames or
silently omit new test cases: selected modules execute whole, unknown files fall
back to full and new consumers trigger a boundary check. Logs and timing receipts
name the selected modules. See the [gate contract](ci-gate-audit.md).

The initial focused native runs passed 33 CI/architecture cases in 27.155 seconds
and 188 offline-component/consumer cases in 242.624 seconds locally. One additional
consumer-boundary regression brings those profiles to 34 and 189 cases. These
measurements preceded that additional test; browser smoke ran concurrently with
the component suite. They are local observations, not new hosted timing or billed
savings claims. The complete native discovery adds four small CI regressions to
the previous 1,399 cases. No application test is retired.

Cheap architecture and consumer checks pass in the scope job before heavy
workers start. Native and browser matrices stop after a failing job, and each runner stops at its
first test failure. Failure reports therefore describe partial execution;
successful full validation still requires every selected case to pass. Backend
and browser matrices remain independent and can overlap. The manual mutation
audit retains complete diagnostic execution. Draft pushes no longer consume the
heavy gate repeatedly before a PR is ready. No scheduled full runs are added.

## First change-based baseline, 29 November 2026

The following selection table records the first pass. The component/draft policy
above supersedes its broader native selection.

The latest successful [PR run](https://github.com/DG-creative-lab/gtm-agent-platform/actions/runs/46282176168)
and [post-merge run](https://github.com/DG-creative-lab/gtm-agent-platform/actions/runs/46283355564)
provide the pre-change baseline. Durations below sum job `started_at` to
`completed_at` from GitHub's jobs API. These are runner durations, excluding
queue time, rather than billed usage or the workflow's elapsed time.

| Run | Backend runners | Interface runners | Scope | Total runner-minutes |
| --- | ---: | ---: | ---: | ---: |
| PR | 23.88 | 15.57 | 0.13 | 39.58 |
| Main after merge | 29.63 | 15.02 | 0.15 | 44.80 |
| Combined | 53.52 | 30.58 | 0.28 | 84.38 |

The first pass proposed omitting the 44.80 runner-minute main check. Subsequent
billing verification established that this public repository's standard compute
is free, so the current policy retains main integration coverage. This baseline
therefore does not represent recoverable private allowance. The final `CI` job
adds a small startup. No new hosted performance result is claimed. Parallel shards shorten
waiting but all runners contribute to usage.

| Changed inputs on a PR | Backend and architecture | Frontend | Browser |
| --- | --- | --- | --- |
| README/AGENTS or non-evaluation docs Markdown only | Skip | Skip | Skip |
| Frontend only, optionally with those docs | Skip | Build, types, format, catalogue | Full |
| Application source, config or Python dependencies | All backend cases; architecture once | Build, types, format, catalogue | Full |
| Backend tests or tooling without shared browser helpers | All backend cases; architecture once | Build, types, format, catalogue | Smoke |
| Shared browser helpers, CI, evidence, unknown or unavailable diff | All backend cases; architecture once | Build, types, format, catalogue | Full |

Smoke coverage creates one interface job, avoiding the previously idle second
runner. Full coverage retains both complete browser partitions.
The scope and final result jobs still run for docs-only PRs. Skipping those heavy
layers does not mean their tests passed. Full browser discovery currently contains
169 cases; the existing 12 smoke identities are retained and the two complete
partitions contain 38 and 131 cases. No native or browser regression is retired.

There is no automatic main, schedule, label-only, live-model or mutation run.
Manual full validation checks both layers; a dispatch with `mutations: true`
runs only the full mutation catalogue. Local commands remain unchanged:

```sh
make test
make arch-check
make interface-check
BROWSER_SUITE=smoke make interface-check
make mutation-check
```

Full main validation is retained. Manual validation is available on any branch
or before release. See [gate purpose and limits](ci-gate-audit.md).
The following sections retain historical policies, allocations and measurements.

## MVP PR gate, 23 November 2026

Every PR still executes all backend cases. Four small CI-selection regressions
bring the suite to 1,100 tests; none of the previous 1,096 cases were removed.
The expensive `SequenceJourneyTests` class now explicitly permits case-level
partitioning because every method backs up a closed class template into its own
SQLite root. Other modules remain whole. Each class runs contiguously on a runner,
and the allocator charges its measured setup cost once per runner which uses it.

Using successful run
[45129497433](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/45129497433),
the old backend partitions cost 462.2, 279.1, 341.8 and 246.4 seconds of test
execution. The new allocation projects about 336.1 seconds each. It builds the
expensive class template on two runners instead of one, adding about 15.1 seconds
of total setup work to shorten the critical path. These are projections using
recorded costs, not runtime guarantees.

Routine PRs now run the 11 existing browser cases listed in
[the smoke contract](../frontend/browser-smoke.json). These cover displayed-subject
approval, exact exports, consent, uncertain-command replay, stop/accounting,
suppression, browser funding and sequence scope. No browser test body or
assertion changed. The complete 118-case portfolio remains available.

The full browser suite runs automatically for product frontend, HTTP adapter,
persistence, runtime, workspace composition, recovery/checkpoint and configuration
changes. Browser tests, shared browser scripts/configuration, CI coverage selection,
and their known Python fixture helpers also require full execution before merge,
even when a PR carries the skip label. Unclassified paths or unavailable change information also select full
coverage. Domain-only backend, non-browser tests/tooling and documentation changes use
smoke coverage while still running every backend test. Main always runs full
coverage. The classifier includes both old and new paths of a rename.

`full-browser-checks` explicitly requests full coverage on a PR.
`skip-browser-checks` retains the existing opt-out for Chromium on other PRs;
build/type and format checks remain. Main, browser test/harness/configuration
changes and unavailable changed-path information require full coverage. An
explicit full label also wins if both labels are present. Labels are a deliberate override, not automatic proof
that omitted browser cases passed.

Only the first interface runner installs dependencies and builds for routine PRs;
the second records that no full partition was selected. Full runs retain both
isolated browser roots and one worker per root. A catalogue check uses actual
Playwright discovery to require every smoke contract entry and verify that the
two full partitions cover all discovered test identities exactly once. Diagnostics
uploads are non-blocking; test, build, type, format and architecture failures still
fail their jobs.

Local `make interface-check` defaults to all browser tests. To exercise the PR gate:

```sh
BROWSER_SUITE=smoke make interface-check
```

The following sections retain previous allocations and measurements.


## Current allocation, 22 November 2026

The current calibration uses successful main Actions run
[45011234477](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/45011234477)
on `5e37b25`. The retained [baseline totals](evaluations/ci-partition-baseline-2026-11-22.json)
include module case and class-setup costs and browser file costs. All 1,096
backend cases and all 118 Chromium cases remain. Backend partitions retain
whole modules; browser partitions retain whole files and one worker per root.

| Allocation | Recorded old partition costs | New allocation using the same costs |
| --- | --- | --- |
| Backend, four runners | 256.1, 255.7, 254.8, 477.7 seconds | 311.0, 311.3, 311.0, 311.0 seconds |
| Browser, two runners | 228.0, 540.2 seconds | 380.8, 387.4 seconds |

These are sums of recorded test costs, excluding job startup and report overhead.
The new column is a projection, not a new Actions run or a timing assertion.
Backend weights now include every measured module. In particular,
`test_sequence_journeys` previously fell back to 9.46 seconds despite costing
229.05 seconds. New modules still use the per-case fallback until measured.
Refresh the table from uploaded timing artifacts when the workload changes.

Browser partition 1 contains chat-review and sequence-journey (38 tests).
Partition 2 contains the other 80 tests, including new files by default.
Playwright discovery was compared with both partitions to prove exactly-once
coverage and no overlap. Unequal case counts are intentional: file costs differ.

Fixture activation now initializes one empty workspace through the actual CLI,
then copies its closed files to a different temporary root for each test. No
campaign, approval, model result or live database connection is shared. The
fixture refuses a retained WAL and checks its original bytes after each test
and at class teardown. The existing restore test also verifies a sibling copy
cannot see the first copy's admitted run. Fresh-root rejection, inspection-only
restores and subprocess crash/restart scenarios still execute their real paths.
The same 23-case module took 51.649 seconds before and 47.864 seconds after in
one local before/after pair. This modest setup saving is not a CI speedup claim.

### Optional browser checks on pull requests

Browser checks run by default. Add the `skip-browser-checks` PR label to skip
only Chromium installation, browser execution and browser evidence upload.
Backend, architecture, frontend type/build and formatting checks still run.
The job summary states that Chromium was skipped. Removing the label restores
browser execution. Label changes trigger a new workflow run on the same PR,
including the other checks; use the label deliberately to avoid redundant runs.
Main pushes always run Chromium, regardless of PR labels. Manual dispatch
continues to run the mutation audit only.

Use the opt-out for a change whose relevant behavior is covered by the retained
backend and build checks. Keep Chromium enabled for workspace behavior, browser
configuration and HTTP/UI integration changes. A successful opted-out run is
not evidence that browser tests passed. GitHub's
[conditional-check semantics](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-jobs-with-conditions)
do not distinguish a skipped check from a successful check for merge gating;
the explicit summary records the difference. No branch protection settings are
changed. Local `make interface-check` always executes browser tests.

Local verification of the new allocation passed 38 and 80 Chromium tests in
382.124 and 403.967 seconds respectively, with zero failures, retries or skips.
A full backend run was executing concurrently; these are local observations,
not new Actions timings.

The sections below retain earlier measurements and their original scope.


Initial measurements below use baseline `0ffba90` (PR #84). The CI branch is
now rebased onto `b88e632` (PR #85), including exact sequence review.

CI runs on Python 3.14 only, including backend, mutation and browser jobs.
Python 3.14 is the minimum required runtime; other versions are not tested in CI. The [gate audit](ci-gate-audit.md) records the justification
and limits of each remaining check, including the cost of compatibility testing.
Backend shards keep modules together, record case and class setup durations and
report estimated versus actual time.
Mutation jobs partition the entire catalogue and reject fixture/loader failures.
All behavioral test cases are retained. Further changes to compatibility cadence
remain explicit support-policy decisions.

## Browser isolation

Two CI jobs use whole-file partitioning with one worker per job and
`fullyParallel: false`. Each job starts its own server: shard 1 uses port 8770
and shard 2 uses 8771. Server roots include the shard and a random UUID. Each
root retains the product's exclusive lock and single-worker constraints.
Tests which create additional fixture servers already use independent temporary
roots and OS-assigned ports. Existing displayed-subject, reload and lost-response
checks remain in the portfolio.

Run a complete local check with `make interface-check`. Run the CI partitions
with `make interface-check BROWSER_SHARD=1 BROWSER_SHARDS=2` and the equivalent
shard 2 command. Build once before running test-only shards concurrently in one
checkout, so two Vite builds cannot write the same `dist` directory concurrently:

```sh
pnpm --dir frontend run build
BROWSER_SHARD=1 BROWSER_SHARDS=2 pnpm --dir frontend test
BROWSER_SHARD=2 BROWSER_SHARDS=2 pnpm --dir frontend test
```

Screenshot paths use Playwright's per-test output directories. Trace/screenshot
outputs and JSON timing reports are scoped by shard and uploaded as separate CI
artifacts. Discovery verification found 108 tests with no missing or overlapping IDs. The initial built-in split had
63/45 cases and concentrated slow files in the first job. Measured file durations
led to grouping chat-review with review-regressions (49 tests), with all remaining
and new files in partition 2 (59 tests). JSON reports support future weight updates. File boundaries
preserve fixture sequencing; unequal counts do not establish unequal wall time.

A pre-existing browser race became visible during concurrent local runs. The
new-brief-after-stop test waited for a three-second fake provider response to
remain in progress. It now uses the existing release-marker fixture to hold the
response until stop, then releases it before checking receipt settlement. The
assertions still exercise actual product state. The lost-audience-confirmation
case also uses the existing ten-second bound for asynchronous preparation
completion after reload, rather than the default five-second visibility bound.

## Production reconstruction

Profiling used this existing real SQLite case, including shared class setup:

```sh
PYTHONPATH=src:tests python3 -m cProfile -o /tmp/sequence.prof -m unittest \
  test_sequences.SequenceTests.test_controls_are_enrolled_but_never_receive_a_step_or_charge
```

The original sample made 593 `decision_evidence` calls, 1,198 current-source
checks and 1,812 `_snapshot` reconstructions. The revised sample retained 593
evidence calls and 1,198 current-source checks while reducing `_snapshot`
reconstructions to 1,219. The comparison measures one case, not the entire suite.
Local concurrent verification contaminated wall-clock comparisons, so no elapsed
speedup is claimed from those profiles.

Reuse lasts only within one `decision_evidence` invocation. A parsed source and
its exact stored row are retained while the report is rebuilt. The final read
queries the current head again and reuses parsing only if every stored field
matches. Changed rows are parsed and validated again. The latest version,
installed attestation and profile are still checked at the original final
boundary. History, exclusions, epochs and time are rebuilt for every evidence
check. No positive readiness or approval result is cached.

The contact regression changes installed attestation after report time and
corrupts stored source bytes within the transaction. Both must reject reuse.
A mutation which skips the final source check must be detected.

## Exact sequence review follow-up

The pure pressure/calendar test now lives in `SequenceReadinessDomainTests`.
It constructs the same recorded synthetic contact values directly and checks
identical pressure thresholds and calendar boundaries. It does not create a
SQLite application, prepare content or grant approval. Its two existing mutation
targets follow the relocated test and must still be detected.

Sequence review templates build only fielddesk. Indirect fixture variants build
one fielddesk template per distinct source variant and keep it for the class.
Population and population-control cases share their identical source template.
Each use copies the template through SQLite backup before any writes. The full
basis regression verifies the cached template has no sequence proposals,
approvals or simulations after exercising a copied store. Migration and
initialization cases retain their own historical database fixtures.

A profile of `test_one_approval_covers_both_arms_and_controls_across_restart`
recorded 3,308 contact-evidence checks and 6,622 current-source checks before and
after the history reuse refinement. Source parsing fell from 6,697 to 3,385 calls.
The history query reuses the already-validated current source only for an exact
stored-row match inside that invocation. All other history rows are parsed and
validated independently. The existing equal-time permission-history regression
also detects a mutation that substitutes the current parsed source for unrelated
history rows. These profiles ran alongside other verification, so their elapsed
times are not a controlled speed comparison.

The new review module has an explicit shard weight rather than the cheap per-case
fallback. Sequence weights initially use the assessment's local module timings;
CI artifacts remain the source for later hosted-run calibration. Wider reuse
across operations or transactions remains deferred until independently profiled
and covered at final authority boundaries.

Rebased verification passed 998 backend tests, all 108 browser tests, architecture,
build, formatting and 79 relevant mutation probes. The complete 510-probe
catalogue was retained but was not rerun in this follow-up. Results and experiment
reruns are recorded in [the validation ledger](validation.md).

## Report-local material reuse

A successful sequence readiness report previously reconstructed the three
channel materials three times: payload validation, campaign validation and the
final current-proposal reconstruction. The report now passes the payload
checker's completed material map to campaign validation. A failed payload
checker leaves no reusable map, so campaign validation retains its independent
fallback. The map belongs only to that report and is never stored on the adapter
or reused by another report, organization, proposal or transaction.

The final `proposals.current()` call still reconstructs every material from
current sources. Final actor, evidence/suppression epoch, approval expiry,
readiness-window, lease and acceptance checks retain their original paths.
The existing checker-failure regression now also changes durable payload bytes
after payload validation succeeds and verifies that the final current check
rejects readiness. A mutation that removes that last reconstruction is detected.
A passing report is bounded to six material reconstructions, down from nine.

Serial local measurements on the same machine and Python used three repetitions
of each unchanged test method, without concurrent verification workloads:

| Case | Before median | After median | Reduction |
| --- | ---: | ---: | ---: |
| Approval, both arms/controls and restart | 16.04 s | 10.83 s | 32.5% |
| Full readiness basis and final expiry phases | 50.03 s | 35.59 s | 28.9% |

Case timings include per-case setup and cleanup and exclude shared class setup.
The [raw measurements](evaluations/sequence-review-material-reuse-2026-11-15.json)
retain all samples, suite elapsed times, Python/platform details, source hashes
and unchanged benchmark-method AST hashes. These are local case improvements,
not a measured whole-suite or hosted CI improvement.

The helper was added before collecting the baseline. When reproducing against
the parent commit, copy the unchanged helper into that checkout first; the
parent already contains its `TimingResult` dependency. Run each phase from the
repository root, on the corresponding source:

```sh
PYTHONPATH=src:tests python3 -m scripts.benchmark_sequence_review \
  --output .local/benchmarks/sequence-review-before.json
# Apply the candidate change, then run serially without other test processes.
PYTHONPATH=src:tests python3 -m scripts.benchmark_sequence_review \
  --output .local/benchmarks/sequence-review-after.json
```


## Contact identity reconstruction, 16 November 2026

Contact connection validation and identity hashing now use their declared string
fields directly instead of converting the entire dataclass. Identity still hashes
the same organization, provider and provider-account values on every access.
Aliases and mapping revisions stay excluded. No authority or identity is cached.

Three unprofiled serial repetitions on the same macOS arm64 machine and Python
3.14.3 measured unchanged test methods. Times include case setup and cleanup but
exclude shared class setup.

| Case | Before samples (s) | After samples (s) | Median before → after |
| --- | --- | --- | --- |
| Approval, both arms/controls and restart | 13.27, 10.44, 10.59 | 13.05, 9.24, 9.18 | 10.59 → 9.24 s (12.8% lower) |
| Full evidence-basis expiry | 35.82, 34.41, 33.53 | 31.88, 29.45, 30.06 | 34.41 → 30.06 s (12.6% lower) |

These are local case timings, not hosted CI timings; three samples with
overlapping ranges are limited evidence. The baseline was `cd3d638`. The
contact-domain SHA-256 changed from `2dde9ffd3f86a15eaec1202db09e31fcafef4d73cc0b0cdfcb62c37af936b61c`
to `c666b08e185b381379f24295bd13ea3ece93d8e57be0a6c123038dcd6f8eaff3`;
the unchanged sequence-review test file hash was
`acd0e9152286afb078b1ffc503cddb13663b63f009be81e24be8c470d26f7f89`.
Run each version separately without concurrent verification:

```sh
PYTHONPATH=src:tests python3 -m scripts.benchmark_sequence_review \
  --output .local/benchmarks/sequence-review.json
```

For the profiled approval/restart case, `asdict` calls fell from 853,572 to
69,205. Both profiles retained 180 material reconstructions, 2,408 contact
evidence checks, 4,822 current-source reads, 29 current-proposal reconstructions,
25 readiness reports and 22 authorizations. Profile timings overlap and are not
a separate elapsed comparison. Final source, reviewer, epoch, expiry, lease and
acceptance checks stay in their original paths.


## Backend critical path, 16 November 2026

The completed Python 3.14 run [43849270917](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/43849270917)
finished in a 12m23s job window. The backend jobs took 11m54s and 12m23s;
the test runners themselves took 703.72s and 734.30s. Sequence cases used
281.08s and review cases 167.90s, excluding class setup. The longest mutation
job took 6m45s; the longest browser job took 5m33s.

CI now distributes backend modules across four partitions using refreshed
Python 3.14 weights from that run. Every test and class fixture runs once,
and each module stays intact. Local callers retain the two-partition default;
CI passes `BACKEND_SHARDS=4`. The existing coverage check verifies both layouts
against complete discovery, including test multiplicity. Replaying that run's
case and class setup durations against the four new groups gives 353.23,
363.59, 364.28 and 356.83 seconds. This is a partition estimate, excluding runner
setup and the production improvement below. It is not a new hosted timing.
The mutation job could become the next critical path. Two extra runner setups
add overhead; four partitions do not reduce total test work by themselves.

`RecordedContactSource` now retains one decoded, validated immutable snapshot
per installed key/version. Each read first resolves organization, version and
installed payload. Reuse requires exact payload bytes; replacement bytes are
decoded and validated again, and missing sources still fail. Nested domain
values and tuples are immutable. Decoded values stay within that adapter
instance. Source identity is still recomputed, and SQLite source integrity,
objections, evidence freshness, reviewer, epoch, expiry, lease and final
acceptance checks retain their existing paths. This optimization applies to
the installed synthetic source adapter, not to future live source readers.

Three serial unprofiled local repetitions on Python 3.14.3 used unchanged
review test methods, including their original assertions and expiry phases:

| Case | Before samples (s) | After samples (s) | Median reduction |
| --- | --- | --- | --- |
| Approval/restart | 9.312, 9.297, 10.313 | 7.286, 7.405, 8.214 | 9.312 → 7.405 (20.5%) |
| Full readiness expiry | 30.207, 36.193, 31.061 | 24.084, 24.280, 24.009 | 31.061 → 24.084 (22.5%) |

[Raw samples, environment, source and test hashes](evaluations/ci-critical-path-2026-11-16.json)
record the comparison. Case times include case setup/cleanup and exclude shared
class setup. Three samples on one local machine do not establish a whole-suite
or hosted CI speedup. No concurrent verification ran during either measurement.

Against the retained post-contact-identity profile of the same approval/restart
case, snapshot deserializations fell from 7,324 to 2,499. Both profiles record
4,839 installed source reads, 4,824 source identity calls, 2,408 contact evidence
checks, 180 material reconstructions, 29 current-proposal reconstructions,
25 readiness reports and 22 authorizations, including shared setup. These are
operation counts, not another elapsed-time comparison.

Full local verification passed all 1,019 backend tests across four concurrent
partitions, with 176, 277, 314 and 252 cases. Runner times were 266.40, 313.07,
367.01 and 360.45 seconds. Fresh discovery matched every executed ID exactly
once. The longest local runner took 6m07s; this measures the candidate on one
shared machine and does not establish a hosted before/after speedup.


## Conversation preparation fixtures, 16 November 2026

A profile of the copy clarification and approved-campaign inspection cases
spent 3.44 of 6.84 profiled test-runner seconds in their two setup methods.
Each case prepared a complete campaign before testing a later follow-up.
Only the two common prepared-campaign classes now share initial preparation.
The planner-clarification and multi-segment preparation classes remain fresh.
Execution-control and legacy-replay classes that borrow these setup methods
also retain their original fresh preparation via an explicit fallback.
No production source, assertion or test method changed.

Each class prepares its template through the original real workflow and closes
all SQLite connections before copying it. A remaining SQLite WAL causes fixture
creation to fail. Every case copies the entire closed workspace, including
SQLite stores and journals, into an independent temporary root, deep-copies the
fake provider state, and opens a new Workspace. The seed's provider patches and
original root are cleaned up immediately. Base review state is read afresh in
each case. Approval, suppression, epochs, source/admission integrity, consent,
lease and acceptance checks continue through the original application paths.

Serial measurements on the same Python 3.14.3/macOS arm64 machine used identical
ordered test IDs and unchanged ASTs for all 72 test methods:

| Measurement, including setup and cleanup | Before | After | Reduction |
| --- | ---: | ---: | ---: |
| Complete two modules, 72 cases | 157.50 s | 73.66 s | 53.2% |
| Four-case cohort, median of three runs | 11.71 s | 7.80 s | 33.4% |

The complete modules have one sample per phase, so their observed reduction
is limited evidence. The repeated four-case suite includes a new class template
on each repetition; its lower amortization deliberately keeps setup cost visible.
[Raw samples, targets, source hashes and AST/ID fingerprints](evaluations/conversation-ci-performance-2026-11-16.json)
record the measurements. No concurrent verification ran during either phase.
Run the complete module measurement from each corresponding checkout with:

```sh
PYTHONPATH=src:tests python3 -m unittest test_conversation_actions test_conversational_copy_revision
```

For the repeated cohort, pass the four recorded `cohort_targets` to the same
unittest command three times in order. Class setup and cleanup must stay inside
each measurement; case timings alone would conceal the shared preparation cost.
A single-case mutation process still pays class preparation plus a copy, so this
change does not promise faster mutation jobs.

Partition weights now use case and class setup durations from successful main
run [43902416003](https://github.com/DG-creative-lab/direct-acquisition-agent/actions/runs/43902416003),
which includes both PR #99 and PR #100. The two affected module weights are
scaled by the measured full-module factor 73.6574 / 157.4971 = 0.46767.
This is a scheduling estimate, not a hosted speedup claim; the other modules use
the observed hosted durations. The four jobs and whole-module grouping remain.
Replaying estimated candidate costs against the old layout gives 340.33,
309.16, 358.92 and 298.75 seconds. The refreshed layout gives 314.08, 326.67,
323.68 and 342.73 seconds, excluding runner setup. Variability and differing
module speedups require validation in the next hosted run.

Final full-backend verification passed all 1,027 discovered cases exactly once
across the new partitions, with runner times of 261.45, 310.06, 322.41 and
321.44 seconds. These concurrent local verification runs overlapped mutation
checks; they are not an additional controlled before/after suite benchmark.
Hosted end-to-end timing remains unmeasured for this candidate.


## MVP routine compute and remaining fixtures, 17 November 2026

Baseline main run 44033513092 (commit 1c88b42) completed 1,033 distinct backend
cases. Its backend runners used 1,154.56 seconds of test-process elapsed time;
backend jobs including setup used 1,190 seconds, and all ten jobs used 3,004
seconds. The first-job-start to last-job-completion window was 394 seconds.
The full 512-probe mutation audit used another 1,180 seconds within that total.
Routine CI now has six jobs: four backend and two browser partitions. The four
mutation partitions are retained as an explicit manual audit, separately counted
from routine CI. See the [gate audit](ci-gate-audit.md#mvp-gate-cadence-and-aion-comparison-17-november-2026).

Four more prepared classes now reuse a quiescent template: native copy revision,
execution controls, execution follow-ups and follow-up preparation. The original
98 per-case campaign preparations become four class preparations plus independent
filesystem/SQLite copies. Every case reopens Workspace and rereads base review
state; mutable fake-model state is copied where inference fixtures are used.
The handoff fixture also supports template restoration while retaining its
original fresh path for callers that do not opt in. Native copy-revision setup
retains a fresh fallback for admission and legacy classes that borrow it.
No production source, authority check, test method or assertion was changed.

Weights were refreshed from the observed baseline module durations without
assuming a speedup for the new fixtures. Hosted timing artifacts will establish
the candidate module costs. Heavy verification runs on GitHub, not locally.
