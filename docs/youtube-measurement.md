# YouTube trusted measurement foundation

This first #133 slice records how an explicitly requested product-demo task
relates to a native YouTube campaign. It is a private local rehearsal with a
fake provider. The optional [owner-funded connector](youtube-demo-provider.md)
adds an explicitly composed external-provider rehearsal, verified with authored
HTTP replies. Neither composition installs a viewer screen, participant endpoint,
ad allocation ledger, posterior update or hosted release.

The [reward contract](youtube-data-reward-contract.md) remains authoritative.
The original instruction-beta-v1 experiment and postal/sequence/external-outcome
learning are unchanged.

## Run the local rehearsal

From the repository root, with Python dependencies installed:

```sh
PYTHONPATH=src python3 -m scripts.rehearse_youtube_measurement --root .local/measurement-133
PYTHONPATH=src python3 -m scripts.rehearse_youtube_measurement --root .local/measurement-133 --inspect
```

The first command requires an empty root. It creates an authored campaign,
three rehearsal assignments, a verified fake result, a lost response and a
mature assignment with no request. The first frozen snapshot contains
`S=1,F=1,U=1,N=3`, no rate, and 1/3 to 2/3 missing-outcome bounds. It observes
the saved fake-provider result without resubmitting and creates an explicit
correction with `S=2,F=1,U=0,N=3`. A fresh interpreter verifies identical
snapshots and zero generation submissions. The clock is an explicit authored
28 November 2026 fixture, not the date of real traffic.

Temporary SQLite state, fake-provider output and reports stay under the ignored
root. The fake output is a one-second PCM WAV test tone. It is not generated
speech, a product-quality evaluation or real user behavior. No key is required.

## Ownership and command path

| Owner | Responsibility |
| --- | --- |
| `youtube/measurement.py` | Native task/reward/window/cohort rules and strict result normalization |
| `youtube/measurement_ports.py` | Narrow measurement journal, task provider and output verifier contracts |
| `youtube/measurement_application.py` | Private commands, reservation before effects, trusted provider observation and verification |
| `adapters/sqlite/youtube_measurement.py` | Complete scoped transactions, authority/currentness checks, exact replay and immutable journal records |
| `adapters/demo_task_fixture.py` | Local fake job receipts and bounded actual WAV parsing |
| `bootstrap.py:build_youtube_measurement` | Explicit composition; normal workspace/chat workers do not install this service |

The same application object offers `create_link`, `revoke_link`, `arrive`,
`request_sample`, `reconcile`, `snapshot` and scoped historical `read`.
This slice registers no HTTP or model-tool observation command. A browser/model
cannot submit a claimed success, output attestation or participant label.

Existing append-only `youtube_requests` rows retain namespaced measurement
records and exact command receipts. Their original update/delete/replacement
guards also protect these records. Schema 28 and all historical payloads remain
unchanged. This is deliberately local and bounded: 1,000 link grants and 10,000
records each for assignments, jobs, results and snapshots per organization/profile.
The writer checks capacity inside the insertion transaction. At the limit,
existing records remain readable and exact replays remain available; a new
append fails atomically, including any related receipt claim. Reads never
silently truncate evidence. Existing over-limit journals are not pruned or
rewritten. This is not a multi-worker or high-volume collection claim.

## Frozen identity and authority

A server-issued rehearsal link binds organization/profile, campaign and brief
revision, authored context/fingerprint, candidate snapshot, exact placement,
creative version/asset hash, review subject, task, reward and policy versions.
The scoped native source and verified bundled bytes are resolved by the server.
This is an explicitly selected rehearsal cell, not an actually issued budget
allocation or proof of Google delivery. No approval is inherited.

Link creation, new arrival and job dispatch recheck the current actor, native
campaign, assets, expiry and revocation. A link expires after 24 hours. The
application resolves scope outside command payloads. Foreign IDs reveal no
metadata or counts. A stored clock floor prevents backdated additions to a
closed cohort after a clock rollback. The final timestamp is captured once,
checked against both the operation and stored floors, and persisted unchanged.
Existing snapshot cutoffs also fence the clock, so a regressed floor saved by
an older writer cannot admit arrivals into an already frozen day.

The trusted local host supplies the visit identity; an assignment ID is minted
on the server. A repeated visit under one link resolves to one assignment,
even with another request key. This does not identify a unique person, deduplicate
visitors across devices or prove independent observations. A future hosted
ingress must provide its own authenticated/scoped protocol and retention policy.

## Task execution and recovery

Each assignment may reserve one `generated-voice-sample/v1` job. The request
hash binds the exact task/text; the journal retains the hash, not submitted text.
The default composition uses only the local fake-provider descriptor. External
rehearsal needs explicit composition and an owner-approved allowance. A changed
request key cannot create another job, and changed task bytes conflict.

Reservation and a separate dispatch marker are saved before provider submission.
Each new job also reserves two result slots: one for its initial observation and
one for recovery if that observation is unknown. The immutable job itself is the
durable reservation; pending capacity is reconstructed from jobs and outcomes
under the SQLite writer lock. Admission and dispatch both check that all pending
jobs fit, including jobs whose provider call is still in flight. Insufficient
capacity rejects a new request before any provider submission or job write.
An initial unknown consumes one reserved slot, keeping the other for a conclusive
outcome. Further distinct unknowns may use only unreserved space. A conclusive
outcome releases the job's remaining reservation, and exact observation replays
consume no capacity. These checks survive restart and do not resubmit jobs.
Older overbooked work can use existing physical space without increasing its
reservation deficit; it cannot authorize new dispatches or increase the row limit.
Concurrent callers cannot submit two jobs. An interrupted reservation or marked
dispatch remains reserved/unknown and cannot automatically resubmit. A provider
timeout or exception does not become a known negative. Reconciliation only reads
the original provider job and may save a verified observation under current
read authority; it does not create an effect. Revoked actors and inspection-only
stores cannot contact the provider through reconciliation.

A successful response must bind the original job and a unique provider receipt,
trusted occurrence time and bounded playable output. The local verifier decodes
PCM WAV framing and checks channels, rate, nonzero duration, payload length and
SHA-256. A malformed/truncated output stays unknown with an `output_unverified`
reason. A later read may resolve the same job/receipt after complete bytes are
verified. Only a conclusive provider failure or the complete no-request
observation is a known negative. Provider-receipt ownership cannot change between
jobs while an unresolved receipt is being reconciled.
Within the shared application store, receipt ownership is enforced across
organizations using the same provider/account. The write transaction checks for
an existing foreign claim using only an existence query, then saves ownership
and the result atomically. A conflict reveals no foreign IDs or payloads.
Existing colliding claims block new observations and snapshot certification;
saved historical receipts and snapshots remain unchanged and inspectable.
A provider job/receipt cannot support a second assignment. Terminal observation
conflicts are rejected. Already completed effects may be observed after link
revocation or campaign edits, without reopening the link or authorizing another job.

Fake-provider receipts may be retained in a separate local directory to model
an external system surviving application-process loss. The hard-exit regression
stops after provider acceptance and before the application receipt, then recovers
by observation with zero repeat submissions. Without a recoverable provider
receipt, the task stays unknown.

## Cohorts, missingness and corrections

Requests and qualifying occurrences have a 30-minute assignment window plus
five minutes of ingestion grace. New requests outside the window are blocked.
A playable task finishing outside the observation window does not qualify.

A snapshot covers the entire closed UTC cell/day, including all link grants
for the same input/cell/reward/policy lineage. Different actor generations and
review subjects cannot split that denominator into favorable subcohorts.
Snapshots require day end plus the full observation/grace period.
Every issued assignment is included. A no-request negative is permitted only
under this closed local fake-provider journal's complete-coverage assumption;
this does not establish real browser or provider tracking coverage.
The external-provider rehearsal uses a separate measurement version and task
configuration. It keeps missing jobs unknown: an admission or preflight failure
can occur before a job is saved, so absence is not certified as no request.

Jobs without a conclusive receipt remain unknown. Early successes do not enter
a point estimate before the complete mature denominator. When `U>0`, the
rehearsal rate is unavailable and only `[S/N,(S+U)/N]` bounds are shown.
Empty cohorts have neither rate nor bounds. These bounds are not credible intervals.

The first snapshot respects each assignment's ingestion deadline. Late receipts
are retained but require an explicit correction referencing the current snapshot,
even if they arrive before initial snapshot creation. An exact replay returns the
original immutable snapshot. Correction requires new evidence and never rewrites
the old snapshot. Native terminal observations remain immutable.

All records have rehearsal provenance. Every snapshot reports zero participant
support, no participant rate, no posterior update and no acquisition-efficiency
estimate. These counts are not fed into the contextual allocator or shared
learning. Real participant support requires separately scoped collection,
permission/retention/deletion, provider admission and delivery evidence.

## Acceptance and remaining work

The focused regressions use real SQLite, competing requests, injected write
failures, changed authority, currentness/expiry, malformed or conflicting provider
data, clock rollback, local output decoding, process loss and fresh-interpreter
inspection. Existing backend/architecture/recovery gates remain required.

This foundation does not close #133. Next slices need the actual generated-product
task adapter and funding/uncertainty contract, trusted hosted assignment ingress
under #70/#130, exact asset delivery under #140/#141, and reviewed findings/reuse
with current source checks. Genuine relevance/cost/latency evidence remains
#144. Public collection, live generation and deployment remain separately scoped.
