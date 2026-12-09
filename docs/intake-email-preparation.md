# Reviewed intake email preparation and exact export

This local workspace capability connects saved company facts and an email-only
campaign brief to a bounded, inspectable synthetic email package. It uses the
reviewed preparation context and source grounding introduced in PR #145. It does
not connect a mail provider or grant delivery authority. Fixed framing remains available without model execution. A separate, explicitly consented v3 option generates framing through the existing inference journal.

## Operating flow

1. Save your company assertions, selected factual claims and qualifications,
   official call to action, and an email-only brief. The installed scope is UK,
   GBP and explicitly synthetic contacts. Review the exact saved revisions in
   Company & brief. Selecting another revision makes the old context historical.
2. Inspect email eligibility and the selected source URLs. Record a source-review
   note and explicitly confirm exact wording, qualifications and official
   sources. The application preserves assertions; the operator checks their truth.
3. Prepare one to six fictional emails. The saved candidate limit bounds the
   batch; an omitted limit defaults to three. The complete batch must fit the
   saved budget at two synthetic GBP minor units per recipient. This amount is a
   demonstration cost, not a provider charge. Fixed framing makes no model call. For generated framing, explicitly allow at most two model requests under the selected model and existing price/token ceilings. One proposes framing and one screens every rendered email.
4. Inspect every recipient, sender, subject, plain text and HTML, including the
   exact product wording, qualification, CTA and opt-out fields. HTML is displayed
   as source text. Fictional contacts have explicit synthetic permission and
   pressure observations. They are not matched to your requested audience.
5. The local reviewer approves or rejects the complete immutable package, with a
   reason. Approval lasts at most one day and cannot outlive source review. The
   local operator can download JSON only while that exact approval remains
   current. Revocation, source edits, expiry, changed actor generations or changed
   recipient eligibility block the download, including an old export URL.

The JSON contains the exact rendered email rows, reviewed source binding,
requirements, product evidence, permission observations, approval and limitations.
It is labeled `SYNTHETIC_ONLY` and `live_send_authority: none`. Sender, recipients
and unsubscribe destinations are fictional. Do not import it into a mail sender.

## Ownership and persistence

Campaigns owns the intake application and preparation port. Creative owns the
existing grounded product builder and email rendering rules. The workflow
composes them with audience permission observations and the public campaign
eligibility policy. Reviews owns the distinct
`synthetic_intake_email_export/v1` subject, decision and export contract.
Bootstrap wires these services through SQLite-compatible adapters; runtime stays
business-agnostic. `EmailCampaignProfile` uses `campaign-profile/v2`; the postal
v1 profile and its exact-type consumers cannot silently accept an email profile.

Preparation writes the original command and exact-context binding atomically in
`intake_requests`, using disjoint `intake-email:` and `intake-email-context:`
keys. The same context cannot be prepared under a second key. Exact replay
returns the original package and original expiry. Reads rebuild the package
from its native reviewed source and validate both bindings. Historical reads
preserve original bytes while reporting current blockers.

Review decisions, revocations and export receipts use the existing
`review_commands` journal, with `intake-email-review:` keys and distinct kinds.
Keys include organization, actor and operation. Each entry hashes its exact
inputs and immutable receipt. A decision identity includes its original request
key so a later decision cannot reuse a revoked identity. Fixed preparation introduces no task or inference reservation. Generation uses the existing runtime and model-call journals and creates no engagement. Neither path introduces a schema migration or second provider journal.

A review subject binds the complete batch and current scoped authority,
objection, suppression and stop rows. Mutations use the database writer
transaction. Review and export recheck source freshness, recipient eligibility,
actor generation and purpose at commit. Downloads acquire the same writer
transaction and reauthorize before returning the exact bytes. A historical
receipt contains no downloadable body and grants no present authority.
Inspection-only restores, read-only services and verified-paused stores retain
history but cannot prepare, decide, revoke, export or download new output.

The loopback workspace has fixed local operator/reviewer identities. Preparing
email or starting or stopping generation can initialize missing defaults through
the existing role API. Configured roles are preserved and preparation history
prevents later automatic role recreation. This is not tenant authentication or
Gateplane onboarding.

The application boundary requires an explicit server-resolved organization and
actor. It uses that scope for source review, preparation, generation, email
review, export and download. The loopback composition alone selects its fixed
operator or reviewer and supplies demo role initialization. A separately composed
caller uses its own actor and native roles. The [Gateplane tester transport](tester-access.md#preparation-review-and-exact-export-opt-in-issue-70)
can explicitly opt into fixed preparation, review and exact export with separate
capabilities and provisioned native roles. Its model-dispatch surface remains closed.

## HTTP and browser recovery

Read endpoints:

- `GET /api/intake/emails/eligibility?context_request_id=...`
- `GET /api/intake/emails/requests/{original_preparation_request}`
- `GET /api/intake/emails/commands/{decision|revocation|export}/{request}`
- `GET /api/intake/emails/exports/{export_request}?subject_id=...`

Commands use `POST /api/intake/emails/{prepare|decision|revoke|export}`.
Preparation uses the exact grounded-preparation fields. Decision, revocation and
export name the original preparation and exact subject/approval as applicable.
Host, Origin, workspace token and `X-Intake-Store` are required for mutations.
Queries, duplicate JSON fields, browser-selected identity and model funding are
rejected. Downloads require the workspace token and current server authorization.

Before dispatch the browser saves the complete command, original store identity
and context fingerprint in versioned session storage. Retry first reads the
original receipt. It repeats the original POST only after a definite absence in
the same store. A store switch, malformed recovery data or uncertain response
retains recovery data and blocks new commands. A successful historical export
reconciliation still needs a freshly authorized download. Changing the selected
context cannot relabel a late command result as the current package.

## Acceptance and evidence limits

The finite portfolio covers two authored companies, exact selected source
wording/qualification/CTA, native permission eligibility, purpose and role
substitution, expiry, revocation, source edits, atomic rollback, lost replies,
restart, original-store recovery and exact downloaded bytes. Native SQLite and
loopback Hrana tests exercise the same application path. Full backend,
architecture, integrated recovery and one-worker browser results are recorded in
`docs/validation.md` and a commit-bound evaluation record.

Loopback Hrana is protocol conformance evidence, not a managed Turso health check.
No live provider, real contact permission, audience match, paid generation,
public hosting, Gateplane session or real sending is established by this slice.
Existing sequence preparation/review/simulation stays separate; this purpose
cannot authorize its execution. Real contact sources, hosted intake generation and a separately authorized live-model quality sample remain future acceptance. Authored gateway responses prove conformance and recovery only.


## Bounded generated framing, issue #131

Select **Generate framing with the connected model, at most two requests** in the
existing evidence form, review the exact selected sources and explicitly confirm
generation. The saved company/brief revisions, context fingerprint, source review,
model settings, complete proposal envelope, screening instruction/tool contract and limits bind the original admission. Recovery uses the stored prompt and tool definitions. The
model receives selected facts and requirements as data. It can propose only
bounded plain subject/opening/question fields and selected fact IDs for every
fictional recipient. Code inserts the exact factual wording, qualification,
official CTA, disclosure and opt-out. Model HTML and new endpoints are rejected.
An independent request screens the complete rendered population against the
selected evidence. Screening grants no fact-verification or approval authority.

Generation has its own immutable context reservation in `intake_requests` and
one native task, committed together. A different request key cannot repeat
admitted generation for that reviewed context, including failed, stopped or
uncertain work. A fixture and generation may coexist under distinct identities;
neither can take the other's original command key. Generating new source
material requires a new reviewed context and its own approval.

Generation status, continuation and stop bind the original operator. A stop
before admission fences only that operator's delayed request. Older stop
markers keep their original meaning. Terminal status reconciliation returns
history with no model connection or spending authority.

The task uses capability `creative.intake_email.v3`. Ordinary campaign workers
leave it unclaimed. Only an explicit generation/resume POST runs its bounded
worker tick. Both inference reservations check the native admission, exact task
plan, exact prompt/model/limits, current source review and operator generation.
The usual lease and run-call budget checks still apply. Credentials remain in
the existing model adapter and never enter intake records or prompts.

Publication follows successful task settlement in a separate transaction. It
reconstructs the candidate from native reviewed intake and the two recorded
inference receipts, checks the exact task result, and rechecks source/authority
before and after the publication write. A crash between settlement and
publication is `ready_to_publish`; explicit resume publishes without a provider.
If source review changed or expired, it remains inspectable and cannot publish.
A stop can also fence this settled-but-unpublished window. A stop arriving before initial admission leaves a cancellation record that rejects its delayed POST. Late call observations
are retained but grant no publication authority.

The resulting `intake-email-batch/v3` and `reviewed-intake-email-export/v3` use
the existing exact-subject review and download routes. Export includes frozen
model settings and receipt hashes and states that framing quality has not been
independently evaluated. Earlier v1 fixture batches and export bytes retain
their original format and meaning. This is a local synthetic email slice, with
no sending, real audience matching, CRM connection or hosted generation access.

Additional routes:

- `POST /api/intake/email-generations` with exact source/evidence fields and
  `allow_model_generation: true`.
- `GET /api/intake/email-generations/{original_request}` for read-only progress.
- `POST /api/intake/email-generations/resume` with the original `request_id`.
- `POST /api/intake/email-generations/stop` with the original `request_id`.

The existing Host/Origin/token/store checks and server-owned local identity
apply. The browser persists the exact source command before dispatch, reconciles
its original status before retry, and retains recovery data when the store or
outcome is uncertain. Reload, navigation, eligibility and progress reads never
reserve or dispatch inference. Recorded responses are reused after lease
recovery; reserved/unknown calls are never repeated automatically. Completed
requests reconcile without a model connection. Stop retains all original
receipts and does not refund or reset the context's call allowance.


### Browser funding and parallel fixture recovery

Before queueing generation, the browser saves the original account binding,
model and tier with the exact source command. Retries require the same binding
and use the saved model/tier even when the selector changes. Reconnecting the
same key in the same tab may replace its short-lived handle. A different account
cannot fund the pending command. A command originally using the server's legacy
funding choice keeps that choice and cannot acquire a newly connected browser
account on retry.

Older saved commands without funding metadata may reconstruct it only from their
native admission. If no admission exists, retry stays blocked and preserves the
original command; stopping that original key remains available. Completed
receipt reconciliation and settled publication need no provider connection.

Generation status is read independently of the displayed email batch. A queued
or interrupted generation retains reconciliation and stop controls beside an
existing fixed batch, including after reload. Reconciliation uses the original
request and funding. Stop makes no model request and does not change the fixed
batch, its approval or its historical receipts.
