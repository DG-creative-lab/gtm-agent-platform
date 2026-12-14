# Gateplane tester access consumer

Status: opt-in local/test integration, updated 10 December 2026. Preparation,
review and export are a separate explicit opt-in under #70. This is not an
activated hosted tester release. The existing
loopback workspace, its token checks, root lock and local identities are unchanged.

A permitted human can save and reopen company/brief drafts, register recorded
email/postal campaign outcomes, preview/import reports, finalize eligible evidence
and retrieve an exact inspected snapshot. The preparation opt-in additionally
allows source review, fixed synthetic email preparation, native review and exact
approved export. Gateplane supplies current identity,
workspace eligibility and access decisions. Native intake and learning services
retain ownership of validation, optimistic revision checks, preview confirmation,
operator attestation, population coverage, maturity, immutable evidence and receipts.

## Contract and ownership

The consumer is pinned to Gateplane commit
`6f09014fe6e5d0d085ad3b471ce1f52def86d88e`. Its
[upstream context contract](https://github.com/DG-creative-lab/agentic-auth/blob/6f09014fe6e5d0d085ad3b471ce1f52def86d88e/docs/architecture/upstream-access.md)
and [human decision contract](https://github.com/DG-creative-lab/agentic-auth/blob/6f09014fe6e5d0d085ad3b471ce1f52def86d88e/docs/architecture/access-decisions.md)
support explicit local/development/test activation. Gateplane #77/#78/#79/#81/#84,
the hosted issuer/owner decision and hosted consumer acceptance remain release gates.
The private client wheel is not ready in that reviewed source. This bounded
standard-library HTTP adapter implements only the existing human workspace
context and read/write decision profile, ready to be replaced by that client.
It imports no Gateplane source into the installed product.

| Claim or effect | Authoritative owner | Enforcement |
| --- | --- | --- |
| Actual human and control credential | Gateplane's configured verifier and upstream issuer | Separate server control Bearer plus actual human evidence on every call |
| Tenant, application, installation and workspace eligibility | Current Gateplane primary authority | Context plus fresh exact capability/resource decision; no positive cache |
| Gateplane workspace to product organization/store mapping | Explicit product operator provisioning | Immutable schema-v29 binding checked on startup, native reads and writes |
| User company facts and requirements | User assertions, preserved as drafts | No fact-verification or campaign authority inferred from saving |
| Recorded outcomes writer | Current Gateplane access intersected with existing native operator | No local role creation on login, registration or replay |
| Learning result and source download | Existing learning service and exact snapshot identity | Coverage/maturity/provenance and native preview checks remain in place |
| Synthetic email preparation, review and export | Fresh Gateplane capability intersected with native source, role and approval rules | Installed only with `preparation_access=True`; exact native subject and current approval remain required |
| Model dispatch, delivery and conversation workers | Not installed in this consumer | Operation allowlist rejects them before native invocation |

The Gateplane principal ID is retained as the native actor. Its pinned issuer and
workspace mapping are durable provenance. A client cannot submit organization,
actor, roles, provider endpoints or store paths. Selecting a different app
instance does not grant membership in that instance's configured workspace.

## Provisioning and migration

Schema 29 adds only `tester_workspace_bindings`. Organization is its primary key;
the Gateplane application/tenant/installation/workspace tuple is independently
unique in the database. The immutable payload also pins store ID, issuer,
attester and source. Update, delete and replacement guards prohibit retargeting.
The migration shares the normal local/remote atomic migration transaction.
Existing company, campaign, actor, artifact and receipt identities are unchanged.
Current-version test assertions advance to 29; historical migration scripts,
saved bytes and legacy cutoffs retain their original versions.

An operator first migrates a dedicated evaluation store, obtains its persistent
store identity, enrolls the matching Gateplane application/control/attester and
workspace relationships, then calls `bootstrap.provision_tester_access(path,
binding)` explicitly. This never creates an operator role. Provision the finite
tester principal's native operator role separately if recorded evidence writes
are intended. Preparation/export needs a native operator, and email decisions
and revocation need a separately provisioned native reviewer. Login, replay and
the preparation opt-in create no roles. Gateplane access and each native role
must both remain valid.

Startup calls `bootstrap.build_tester_access(path, binding, endpoint=...,
control_credential=..., origin=..., environment=...)`. It opens only an existing
schema-29 live store with an exact durable binding. It does not migrate,
provision users, repair mappings or select a local operator. The credential
supplier is trusted server configuration, not a browser field. Protect its
secrets and lifecycle outside this app's data and artifacts.

Each app instance has one explicit workspace binding. No arbitrary root or
organization selector is exposed. Separate provisioned scopes can use disjoint
organizations in one SQLite database; transactions still use native SQLite
locking. This consumer does not introduce a hosted storage configuration,
distributed lock or multi-worker release contract. Local SQLite retains its
commit-time authorization deadline hook. The explicitly selected remote intake
composition below uses the same schema-29 bindings and native writers.

### Remote intake composition, issue #70

This acquisition-side slice supports company/brief save, list and exact revision
reads over the existing remote libSQL adapter. This is opt-in local/test protocol
conformance, not invitation/login implementation or hosted activation. Gateplane's
browser-session reference is itself local/test only; the invitation email-code
amendment remains planning work. Do not create a second login or membership
registry to bypass that upstream release dependency.

Explicit operator setup first migrates a dedicated remote store through the
existing database composition and reads its persistent identity. Then use
`provision_tester_access(None, binding, remote_storage=settings)` and
`build_tester_access(None, binding, remote_storage=settings, ...)`, where settings
contains the server-owned database URL/token and the other arguments remain as
above. Both operations open only an existing current-schema remote store. They
never migrate, import a local root, repair mappings or create roles. A non-null
local path with remote settings is rejected. Each fresh instance must provide
the same immutable workspace/store binding and current server credentials.

By default only the six `companies`/`briefs` operations are installed remotely.
`preparation_access=True` adds the twelve preparation/review/export commands below
using the same guarded database and explicit native roles. Recorded outcomes,
model operations and queued work remain unavailable remotely. The local SQLite consumer keeps its existing
recorded-outcomes operations. Neither composition offers browser cookie login.

Remote writes repeat current authorization after native rows and the exact
receipt have been staged. An expiring access window rechecks the original wall
and monotonic bounds immediately before commit dispatch. The Hrana final batch
also checks a bounded dispatch-to-expiry window using the database SQL clock;
COMMIT depends on that statement succeeding in the original transaction. An
expired, missing or obviously inconsistent SQL clock prevents commit. Installing
the guard freezes the connection for final COMMIT or ROLLBACK, so alternate final
SQL cannot bypass it. Other remote writers retain their existing behavior.

The database clock must agree with the application/authority clocks. This is not
a distributed transaction with Gateplane: revocation can race its last authority
snapshot, and the SQL check cannot cancel an already admitted COMMIT. A managed
provider clock/latency probe, hosted permissions, production topology and session
revocation remain release gates. A rejected or lost commit reply always directs
the caller to its original command. No transaction body or COMMIT is repeated
automatically; a fresh authorized instance can reconcile its exact native key.

The remote acceptance corpus uses real SQLite over a loopback Hrana fixture and
an independent Gateplane protocol peer. It covers fresh-process reads, separate
organizations, original scope/actor, duplicate commands, commit revocation/outage,
delayed/expired commit windows and lost-acknowledgement recovery. These fixtures
establish neither a live issuer nor managed Turso behavior.

## API and capabilities

The new boundary is a separate ASGI callable, not the loopback `http.server`.
Before a new action, `POST /api/tester/context` with `{"operation":"companies.list"}`
resolves current workspace eligibility and returns an opaque `scope_id`. This
identity grants no execution permission. Freeze it with the original request,
including through a lost response or reload. `POST /api/tester/commands` accepts:

```json
{"operation":"companies.list","arguments":{"after_id":"","limit":50},"expected_scope":"<original scope_id>"}
```

It requires the exact configured Host and Origin, JSON and a single actual human
Authorization Bearer credential. Cookies, duplicate headers/JSON keys, credential
query parameters, unknown fields and oversized bodies reject. Requests and
responses are not cached. This bearer boundary adds no CORS, session store, invitation mechanism, OAuth
flow or browser credential persistence. The separate browser composition below
uses a server-only proof port. A later BFF must use Gateplane's
reviewed login/session contract; it cannot substitute an identity DTO for proof.

The outer request limit is six times four MiB plus 64 KiB of metadata, allowing
the worst JSON string escaping of one native evidence source. The native parser
still rejects source text above four MiB and retains its event/population limits.
Transport capacity does not enlarge those native evidence contracts.

| Operations | Gateplane capability | Decision effect |
| --- | --- | --- |
| `companies.list/get`, `briefs.list/get` | `acquisition:intake.read.v1` | read |
| `companies.save`, `briefs.save` | `acquisition:intake.write.v1` | write |
| `outcomes.list/view/snapshot/download/receipt` | `acquisition:outcomes.read.v1` | read |
| `outcomes.preview` | `acquisition:outcomes.write.v1` | read |
| `outcomes.command` | `acquisition:outcomes.write.v1` | write |

These default grants confer no preparation or generation entitlement. The
separate preparation opt-in requires the distinct capabilities below. Recorded outcomes
permission covers the supported email/postal evidence in that workspace, not a
channel-specific read filter. Do not grant it as a side effect of a single-channel
subscription. Per-channel evidence filtering remains a separately scoped extension.
Platform admin labels and login success do not bypass any operation's capability.

`save` uses the existing exact intake payload. Outcomes `preview/command/receipt`
require an explicit `register`, `import` or `finalize` operation. A download
requires cohort ID, report ID and the displayed `snapshot_id`; successful output
is the same exact JSON envelope as the inspected snapshot. Existing raw-source
parsing, synthetic/recorded labels and historical/current comparison distinctions
remain in the native workflow. There is no mutable path-based file download.

## Preparation, review and exact export opt-in, issue #70

Trusted composition may pass `preparation_access=True` to `build_tester_access`
for either the existing local SQLite store or explicit remote store. The default
is false. Existing consumers therefore keep their original operation allowlist.
This flag selects installed product operations; it grants no user permission.
The operator must separately configure the exact capabilities and read/write
rules in Gateplane's current membership, installation, workspace and trusted
policy configuration. Intake grants and platform-admin labels cannot supply them.

| Additional operations | Required capability | Effect |
| --- | --- | --- |
| `contexts.preview/history/request`, `emails.eligibility/view/receipt` | `acquisition:preparation.read.v1` | read |
| `contexts.confirm`, `emails.prepare` | `acquisition:preparation.write.v1` | write |
| `emails.decision/revoke` | `acquisition:email_review.write.v1` | write |
| `emails.export` | `acquisition:email_export.write.v1` | write |
| `emails.download` | `acquisition:email_export.read.v1` | read |

Use the existing context and command endpoints, freezing the original `scope_id`.
`contexts.preview` takes `brief_id` and `brief_revision`; `contexts.history`
takes `brief_id`; `contexts.request` takes `request_id`. Confirmation takes
`payload` with the existing exact preparation-review fields. `emails.eligibility`
takes `context_request_id`; `emails.view` takes the original preparation
`request_id`. Preparation, decision, revocation and export each take `payload`
with the existing exact email command fields. See [email preparation](intake-email-preparation.md).
`emails.receipt` takes `operation` (`decision`, `revocation` or `export`) and
`request_id`. It returns historical evidence without downloadable content.

`emails.download` requires the original export `request_id` and exact displayed
`subject_id`. It returns JSON with `store_id`, `subject_id`, `content_type`,
`content` and `content_sha256`. `content` is the exact UTF-8 native export, including
its final newline. Its hash matches the immutable export receipt. Each download
rechecks current source, recipient eligibility, native operator/reviewer
state and the exact unexpired, unrevoked approval; a cached receipt is insufficient.
Fresh Gateplane permission is also required at dispatch, transaction completion
and return. Export and download resolve the exact native approval inside their
original transaction and freeze its remaining wall-clock and monotonic lifetime
before the remote decision. The commit guard uses the earlier of that original
native deadline and the fresh Gateplane window, including Hrana's final SQL-clock
check. A delayed allow cannot extend approval. The same bound survives the final
response check, so expired approval cannot release download content. Historical
receipt inspection remains a separate read and does not acquire that authority.
A later revocation can still race the last authority snapshot within the
documented bounded window.

The installed path uses visibly fictional contacts and fixed framing. It invokes
no model gateway, creates no task or inference reservation and confers no delivery
authority. The reviewed upstream human read/write profile explicitly excludes
paid/provider dispatch. Model admission, connection ownership and credential
lifetime therefore remain a subsequent contract slice, as agreed for this build.
No login/BFF, React composition or hosted activation is added here.

## Decision use, commits and recovery

The native resource attested to Gateplane is the provisioned workspace data
scope. Target is `acquisition/workspace/<workspace UUID>`; subject profile
`acquisition-workspace-subject.v1` hashes the complete durable mapping. Input
profile `acquisition-tester-input.v1` hashes the actor, operation and exact frozen
arguments using existing canonical serialization. A native request ID binds a
stable v2 decision key scoped by the complete workspace binding, actor, outer
operation and nested native outcome operation. Registration, import and
finalization can reuse a native request ID; different workspaces in the same
installation remain independent. Changed inputs within the same scope still
conflict. Existing Gateplane assessments remain historical; a retry obtains a
fresh assessment under the new key and reconciles the original native receipt.
No company description, raw report or credential enters Gateplane facts/audit.
Native object IDs and revisions remain bound through the input hash and checked
by organization-scoped product queries.

Before dispatch, the consumer checks fresh context and an exact allow. Writes
perform another decision check after native result/audit/receipt staging inside
the SQLite writer transaction. Rejection or outage rolls the entire transaction
back. SQLite's COMMIT authorizer rechecks the returned decision's monotonic and
wall-clock expiry, including scheduling delay after the remote reply. Reads,
downloads and historical receipts also require a fresh check before returning.
Unsupported schemas/obligations, substituted actor/scope/target/hashes, missing
authority versions, expiry and unknown outcomes are unusable.

Both mandatory product obligations are honored: the durable native resource
binding is rechecked and native confirmation rules remain installed. When the
preparation opt-in is selected, write obligations additionally retain the native
operator/reviewer roles, exact email subject and distinct export approval purpose.
Gateplane approval cannot substitute for those product decisions. Model and
delivery commands remain absent, so no capability or actor label can trigger
inference or sending.

Gateplane and SQLite do not share a transaction. A revocation committed after
the last Gateplane authority snapshot can race a product commit within the
remaining decision window, capped at five seconds and shortened by token expiry
and observed network time. This is not instantaneous fleet revocation.

An acknowledgement can be lost after the native commit. A final permission
failure does not undo that commit or make a new request safe. Error envelopes
direct callers to reconcile the original request. Retrying reauthenticates and
reevaluates current permission before recovering the original native receipt.
The frozen context identity binds the durable workspace mapping and actor. A
different legitimately provisioned workspace or a different authorized actor
returns conflict before native dispatch. A recovering client must retain the
original `expected_scope`, never replace it with a new handshake result. A fresh
login for the same actor and mapping can still reconcile the original receipt.
No request, provider operation or credential exchange is automatically retried.
An outage returns 503, never cached authority or the local operator.

Restored inspection-only roots stay inspection-only. Startup refuses them; old
snapshots remain inspectable through the existing authorized offline process.
Forward migration preserves binding history; binaries that support only schema
28 refuse the newer store. Reverting to an old writer, deleting a binding or
retargeting an existing organization is not a supported rollback. Restores need
current Gateplane verification and the existing inspection/reconciliation gate.

## Verification and remaining release gates

`test_tester_access` uses an independent protocol peer plus real SQLite and ASGI,
two organizations, fresh-process reads, actor removal, exact replay/download,
commit-time revocation/outage/expiry, retargeting, malformed responses and atomic
migration interruption. This is not a live identity-provider proof. The preparation corpus in
`test_tester_preparation_access` adds two authored organizations, staged-write
revocation, separate capabilities/native roles, historical receipt versus current
approval, source edits, lost export acknowledgement, remote fresh-instance reads
and a local fresh-process exact download. It proves zero model calls/tasks.

`scripts/check_gateplane_consumer.py` separately runs the actual pinned Gateplane
context/decision routes over HTTP, migrated disposable PostgreSQL and the native
product store. Its RSA/JWKS/introspection fixture is synthetic. Run it from the
product using Gateplane's existing verification environment:

```sh
/path/to/gateplane/venv/bin/python scripts/check_gateplane_consumer.py \
  --gateplane-root /path/to/clean/pinned-gateplane \
  --postgres-bin /path/to/postgresql/bin \
  --output /tmp/gtm-gateplane-conformance.json
```

That opt-in script covers the original intake profile, not the new preparation
capabilities. A composed pinned-Gateplane preparation probe remains unexecuted.
The script refuses another Gateplane commit or dirty checkout, creates its own
temporary loopback database, and stops/removes it after the check. No production
database, real credentials, cloud resource or paid provider is used. It is opt-in
because this repository's ordinary tests remain dependency-free and must not
silently depend on a neighboring private checkout.

Before online tester activation, complete the private client and hosted Gateplane
release contract, invitation/login/BFF integration, finite tester expiry and
operating ownership. Then integrate the hosted React/API and remote storage
composition, channel-specific grants/connection scope, retention and restore
drills, bounded queued/resumed-work authorization and actual two-visitor hosted
acceptance. This slice does not close #70 or Gateplane #82 and authorizes no
deployment, real campaign data, paid inference or outbound delivery.


## Offline browser/API composition, issue #130

`bootstrap.build_tester_workspace` is a separate explicit local/development/test
composition. It serves `frontend/dist/tester.html` at `/`, plus a fixed snapshot
of built assets. It does not serve the loopback index or its `/api/intake`,
`/api/state`, worker, provider or connection routes. The normal loopback entry
point and bearer-only tester API retain their existing defaults. The React
build emits both entry points; `tester.html` contains no operator token.

The tester entry reuses Company & brief, preparation-context review and the
synthetic email preparation/review/export screens. It omits planning, postal
preparation, provider settings and generation controls. Its bounded transport
maps those existing client calls to the installed native tester commands.
Unsupported calls reject locally and the server allowlist independently rejects
model dispatch. No second generation, funding, approval or receipt journal exists.

`POST /api/tester/session` takes an empty JSON object and an opaque identity-BFF
cookie. The server resolves actual human proof through `TesterBrowserSessions`,
then obtains current Gateplane context. It returns only native store identity,
verified actor, opaque scope and a session-bound CSRF token. This DTO grants no
product authority. The client keeps CSRF in memory and never receives upstream
human, control-service or provider credentials. `POST /api/tester/commands` uses
the cookie plus `X-Tester-CSRF`, exact configured Host/Origin, JSON and the original
opaque `expected_scope`. Bearer, loopback-token and browser store-selector headers
are rejected. The existing bearer `/context` route is absent in this composition.

The proof port is an explicit **consumer-owned local/test contract**, not a new
Gateplane API. Its `resolve(cookie, csrf)` must validate opaque session proof and
session-bound CSRF against the BFF's authoritative shared store. Its
`check(original_proof)` must freshly verify that same binding, lineage, finite
expiry and current revocation/replacement state, without refreshing credentials.
It returns a bounded `AccessWindow`. Failures must remain denied/unavailable;
there is no memory cache or local-operator fallback. Bootstrap requires the
adapter explicitly and installs no default implementation.

The session deadline is frozen with wall and monotonic bounds before remote
context/decision work. Fresh proof checks intersect with Gateplane permission
before dispatch, after native staging and before return. Native approval expiry
continues to narrow that window. SQLite and Hrana commit guards receive the
intersection. A session expiring during an allowed RPC cannot gain more time.
As with the underlying authority profile, this is bounded current checking, not
a distributed transaction with the identity store or instant global revocation.

Browser recovery records use a separate `tester:` namespace and freeze actor/
workspace scope before dispatch, alongside existing store, payload and original
request identities. They cannot be automatically retried in a different account
or organization, including when the physical store ID is the same. Reopening the
original account reconciles the original native command. Denied, unavailable or
uncertain results retain recovery data. A native validation refusal clears pending
state only when the scoped native receipt is verified absent and fresh access
still allows that classification. Existing conflicting receipts and unknown
commits never receive a `not_saved` flag. Rejected source reviews require an
explicit source reload and fresh confirmation before a new request. Download
bytes must match the exact
subject, original store and server SHA-256. A new explicit download can create a
new export audit command; replaying an original export command cannot duplicate
its effect. Checks of workspace access preserve unsaved form state.

### Upstream and release boundary

The reviewed [Gateplane browser-session reference](https://github.com/DG-creative-lab/agentic-auth/blob/6f09014fe6e5d0d085ad3b471ce1f52def86d88e/docs/architecture/browser-sessions.md)
remains local/test only. Its public `/session` DTO exposes identity and CSRF,
not actual human proof for product commands. At this pin `create_backend` supplies a supported asynchronous, server-only
`resolve(cookie_header, csrf)` / `check(original_proof)` contract. Private candidate wheels and an explicit optional consumer adapter are described
below. There is no published release or implicit browser composition.
Do not import private BFF internals, decode its encrypted Redis records here,
accept that DTO as a credential or introduce a second login/session store.
An explicitly supplied identity ASGI application may own `/login`, `/callback`,
`/session` and `/logout`, including its startup readiness and security checks;
none is installed by default. This is **explicit local/test composition, not
hosted login activation or full #130 acceptance**.

`tests/tester_browser_fixture.py` supplies only an authored disposable proof
adapter for automated evaluation. It is outside production source, issues no
login and must not be deployed or used with real credentials. Chromium evaluates
the real built bundle and native SQLite service against this adapter and the
authored Gateplane peer. Separate tests exercise the browser guard over loopback
Hrana. These tests prove product-boundary behavior, not live issuer, BFF Redis,
managed database or hosted provider conformance.

Before hosted activation, confirm deployment ownership and topology, verify
managed database clocks/uncertain commits, and accept backup, retention and
restore procedures. See [remaining hosted preparation](hosted-platform-preparation.md)
and [workspace checkpoints](workspace-checkpoints.md). Model funding, durable
credential storage and provider-dispatch authority remain separate gates. No
migration, customer-data operation or release is performed by this composition.


## Actual browser and issuer conformance

The tester entry has a same-origin POST sign-in control, with no token or scope
input. Its fetch requests JSON navigation from the BFF, then visits only the
returned HTTPS authorization URL. This keeps exact Origin verification under the
page's no-referrer policy; native form navigation can send `Origin: null`. Compose the upstream backend with `return_to_workspace=True` so a
successful callback returns only to `/`. Sign-out uses the BFF's session CSRF and
remains available after native workspace permission is denied. An unavailable
logout is not shown as successful unless the BFF explicitly reports local closure.
Pending original commands remain in their existing recovery namespace. If another
tab replaces the opaque session, a CSRF refusal discards only the stale CSRF. An
explicit sign-out retry reads current BFF CSRF without switching the original
native workspace binding or automatically replaying any native command. A
`/session` 401 still requires a BFF logout acknowledgment to cancel pending
sign-ins. Starting sign-out aborts access checks and rejects buffered responses
before they can update cached session proof or resume the UI; a new explicit
access check is required to resume it.

`scripts/check_gateplane_consumer.py --browser` is the continuing operator check
for the actual Chromium, real HTTPS issuer, encrypted Redis and native intake
composition. It requires the exact clean Gateplane pin above, pinned Gateplane
test dependencies plus `requests`, local Docker, a dedicated Redis, matching
PostgreSQL tools, Node, locked frontend dependencies and Chromium. Build the
frontend first. For example, with disposable Redis on port 26380:

```sh
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend exec playwright install chromium
pnpm --dir frontend run build
REDIS_PORT=26380 AUDIT_LOG_ENABLED=true python scripts/check_gateplane_consumer.py \
  --browser --gateplane-root /path/to/clean/gateplane \
  --postgres-bin /path/to/postgresql/bin --output /tmp/acquisition-browser-proof.json
```

Use Gateplane's Python test environment for this explicit cross-source check.
The runner creates and removes its own PostgreSQL cluster/database and HTTPS
Keycloak. It binds the product fixture at `https://localhost:18768` and refuses an
occupied port. All users, organizations, drafts and client secrets are disposable.
The only certificate relaxation is the Chromium fixture's self-signed localhost
certificate; the actual server-side issuer verifier pins that generated CA.

The runner-owned helper and Node driver are not installed product adapters. Their
bounded async-to-sync bridge uses only upstream `resolve` / `check`, translates
failures, cancels timeouts and intersects finite session windows with the native
access checks. No private Redis decoding, identity DTO credential, local operator
fallback or additional session registry is used. Client credentials arrive over
stdin, never command-line arguments or browser storage. ASGI access logging is
disabled for one-use callback URLs. The redacted report binds source fingerprints
and distinguishes real issuer evidence from exclusions.

The journey covers login, company save with a deliberately lost reply, explicit
reconciliation of the exact original request/scope, brief save referencing that
company revision, and exact reopen through newly built BFF/native instances sharing
Redis and SQLite. It then revokes SQL membership and checks workspace denial and
local logout. With membership restored, a pending second-tab sign-in is canceled;
its callback must reject even after the old opaque login cookie is restored.
Native revision/request counts independently verify two original
receipts and no model or review effect. The source mode recreates instances within
one backend process. The installed mode below terminates and launches a fresh
consumer process. Neither mode proves managed libSQL, hosted provider ownership,
deployment or operating/restore acceptance.

## Installed local/test startup

The private tester distribution adds `acquisition-tester --config FILE` and
`python -m acquisition.entrypoints.tester_browser --config FILE`. Its optional
`browser` dependencies are `gateplane-access-client==0.1.0`,
`gateplane-browser==0.1.0` and `uvicorn==0.37.0`. Install the reviewed wheel files
and their recorded SHA-256 values explicitly. These candidate artifacts are not
published to a public registry. Normal source development and the default
Acquisition installation retain their dependency-free native behavior.

Build the product wheel with `python scripts/build_tester_distribution.py OUTPUT
--commit COMMIT` using Python 3.14, pip, Node and pnpm. It builds the frontend from
that committed source in a temporary stage and includes only the native Python
package, configuration assets and built frontend. Secrets, databases, reports,
test fixtures and developer environment files are excluded. The artifact's source
manifest and external wheel-hash manifest bind the inputs. The source checkout's
configuration paths remain available for existing development; installed startup
uses package-owned configuration and tester assets.

The version-1 operator configuration is strict JSON with `schema_version: 1`, matching
explicit `environment` / `APP_ENV` (`local`, `development` or `test`), `binding`,
an existing absolute `database` path, HTTPS `gateplane_origin`, `profile`,
`control_client_id`, `secrets`, `listen`, and optional absolute `ca_file`.
`profile` uses the public Gateplane BrowserProfile fields, with an embedded
ApplicationRegistration and optional invitation profile. The application and
issuer must match the immutable native binding. Its origin is exactly
`https://localhost:PORT`; the listener accepts only `127.0.0.1` and explicit
existing certificate/key paths. Proxy headers and access logging are disabled.

Version 2 selects the explicit remote intake profile. Replace `database` with
`storage: {"kind": "libsql-hrana-v3", "url": "libsql://YOUR-DATABASE.turso.io"}`
and add `database_token: "ACQUISITION_DATABASE_TOKEN"` to `secrets`. The value is an
environment-variable name. Inline database credentials and mixed local/remote
selectors are rejected. The existing adapter validates the supported Turso libSQL
origin; this does not select the distinct newer Turso Database engine.

Remote startup opens only an already migrated schema-29 store with its exact
immutable organization/installation/workspace/store mapping. It performs schema
and binding reads without migration, provisioning, local fallback or native role
creation. Store outages and mismatches fail startup. The remote profile installs
only company/brief list, get and save. Preparation, inference, review, exports and
recorded outcomes retain their separate activation and authority contracts.
The existing version-1 local preparation profile keeps its prior behavior.

The session response's `preparation_enabled` boolean describes the installed
workflow, not current permission. The paired frontend hides preparation in the
remote intake profile and refuses a changed workflow during access rechecking
without discarding original requests. Every command still obtains current session
and operation authority on the server. Serve the frontend and API from the same
reviewed package; mixed-version bundles are not an accepted deployment profile.

`secrets` maps `human_client_secret`, `control_client_secret`, `redis_url` and
`redis_encryption_key` to uppercase environment-variable names, not secret values.
Redis requires TLS except for a disposable loopback service. The browser package
requires explicit APP_ENV and retains startup/request-time production denial.
There is no issuer selection, migration, provisioning, role creation, credential
refresh or local-operator fallback. `--check` validates configuration, installed
package versions/provenance against the exact reviewed Gateplane commit, the TLS
certificate/key pair, pinned Uvicorn runtime
and the existing native binding. Remote checks contact the native store and
report `network_availability: native_store_checked`; local checks retain
`not_checked`. Neither checks current human permission or issuer, Gateplane and
session-service health. Actual serving requires BFF
lifespan readiness and an authoritative shared session store.

The optional installed bridge owns no session registry. It calls only the public
BFF `resolve` / `check` API from synchronous native workers through a bounded
owning-event-loop bridge. Calling from the owner loop, shutdown, timeout, invalid
proof and store failure remain denied/unavailable. Both original session deadlines
and fresh native permission/commit guards remain effective. A new server process
reconstructs the same session and native scope from Redis and the provisioned
store. Private wheel distribution and local/test startup do not activate a hosted
provider or complete managed-database, restore or pilot acceptance.


For the installed conformance mode, first build the three wheels at the exact
reviewed commits. Install them and the constrained browser dependencies into a
fresh Python 3.14 environment. The Gateplane build exports `constraints.txt`;
use it with `pip install --constraint constraints.txt` for the public dependency
closure, then install the explicit wheel paths. Do not use editable installs.
Run from a clean committed Acquisition checkout with Gateplane's test Python.
Choose a new output path for each run; an existing report is never overwritten.

```sh
REDIS_PORT=26380 AUDIT_LOG_ENABLED=true python scripts/check_gateplane_consumer.py \
  --browser --installed-python /path/to/clean/venv/bin/python \
  --gateplane-root /path/to/clean/gateplane \
  --gateplane-runtime-commit EXACT_AUTHORITY_COMMIT \
  --postgres-bin /path/to/postgresql/bin --output /tmp/acquisition-installed-proof.json
```

The authority-service source and installed packages have separate identities.
The optional `--gateplane-runtime-commit` selects an exact full Git commit for the
server under test, including a main promotion/merge; it defaults to the reviewed
package commit. The selected Gateplane checkout must match that revision and be
clean. Proof output is staged until disposable-service cleanup finishes, then both
source checkouts are checked again before final evidence is retained. A changed
source, failed proof or failed cleanup leaves no new success report. The report records
`gateplane_runtime_commit`, its tree and `gateplane_package_commit` separately.
This flag belongs only to the disposable proof runner: it cannot change the
installed client's exact package pin, activate a provider or establish broad
server/client compatibility. Review the selected runtime and applicable migration
and operating gates independently.

Only the parent fixture uses source checkouts for disposable issuer/authority
provisioning. The consumer launches with `-I` from an empty directory, no
`PYTHONPATH` or `PYTHONHOME`, public wheel imports and HTTPS to the authoritative
service. Its configuration check binds the embedded product source commit and
reports both Gateplane package commits plus manifest/package fingerprints. The
runner and standalone startup require both to equal the reviewed Gateplane pin in
`acquisition.adapters.installed_browser.GATEPLANE_COMMIT`; the runner reuses that
single installed-contract pin. Equal version numbers cannot substitute for this
provenance. Matching wheels from another attributable commit, mixed wheels and
unattributable wheels fail startup. Updating the private dependency requires a
new reviewed Acquisition build; operator configuration cannot override the pin.
The configuration check also loads the TLS certificate/key pair and verifies the
pinned Uvicorn dependency without opening a listener. It
rejects native Gateplane/API/ORM imports. The driver terminates and starts a new
consumer process before reopening the exact native data through the browser.
The remaining login, lost reply, revocation, logout and canceled callback checks
are shared with source mode. `scripts/check_tester_installation.py --wheel FILE
--output FILE` separately checks the default native wheel in a fresh environment
without the optional browser packages; CI retains that report.


Add `--remote-intake-fixture` to the installed `--browser` command to join actual
HTTPS Keycloak/Chromium/Gateplane/Redis with the remote intake profile. The parent
owns the shared `tests/turso_wire.py` authored Hrana peer backed by real SQLite.
The isolated installed child uses the canonical launcher with a proof-only wrapper
that redirects its validated database transport to that peer. No product URL
allowlist or production activation guard is relaxed. Durable row counts are read
independently from the fixture's SQLite file. Reports record the fixture source
hash and `managed_storage_verified: false`. This establishes joined protocol,
scope, recovery and process-restart evidence; actual provider TLS/authentication,
clock/topology, managed outages, concurrency limits and restore acceptance still
require the selected managed provider and operating owner.
