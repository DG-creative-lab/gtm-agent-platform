# Owner-funded YouTube demo provider

The campaign owner funds requested voice demos through their own connection and
a bounded campaign allowance. Visitors do not supply provider keys. This slice
implements the private Python workflow and an ElevenLabs connector; verification
uses authored HTTP replies and test-tone audio. Genuine speech generation and
hosted participant collection remain unverified and are not activated by merging.

The normal workspace and existing fake-provider rehearsal stay offline. No new
screen, public endpoint or model tool installs this connector.

## Workflow and ownership

1. An explicitly composed owner session selects a connection, workspace, voice
   and the pinned `eleven_flash_v2_5` / WAV profile.
2. A purpose-specific funding-authority port authorizes the owner/connection;
   draft permission alone is insufficient. `create_allowance` binds that authority's
   identity/generation, current owner generation, campaign input, provider
   connection generation, expiry and permitted provider text use. Limits cover
   requests, total UTF-8 input bytes and per-request bytes.
3. A new request checks scope, source currentness, allowance and result capacity.
   Only then does account-only preflight verify the key's workspace with ElevenLabs.
4. Admission is checked again in the SQLite writer transaction. The immutable
   job reserves input volume and both initial/resolving observation capacity.
   The allowance and task window are revalidated at the same final timestamp saved
   as the clock floor. A dispatch marker is committed before one generation POST.
5. The adapter freezes method/URL/body identity, claims the job locally, validates
   returned WAV bytes and captures the reply before handing it to application code.
6. Native observation verifies the exact job/request, playable output and account-wide
   provider receipt ownership. Scope or authority changes can withhold publication
   without repeating the external effect.
7. `reconcile` recovers a captured reply without another network request. Authorized
   `read_output` returns only bytes matching a committed verified result, checking
   current read authority again before returning them.

| Owner | Contract |
| --- | --- |
| `youtube/demo_admission.py` | Provider descriptor, allowance limits, input units and normalized metadata |
| `youtube/measurement_application.py` | One private command path, account preflight, generation and verified output inspection |
| `adapters/sqlite/youtube_measurement.py` | Current authority, atomic reservations, replays, revocation and receipt ownership |
| `adapters/elevenlabs_demo.py` | Bounded HTTP, workspace verification, credential containment and private captured replies |
| `adapters/local_demo_funding.py` | Explicit local owner-session funding permission for the private rehearsal |
| `bootstrap.py` | Explicit external rehearsal composition; default behavior stays fake |

The existing immutable schema-28 journal is reused. The grant's reference link
selects campaign/task lineage; it does not grant public delivery or publication.
The local owner role is not proof of hosted Gateplane membership. #70/#130 retain
that identity/connection/composition responsibility.

No funding authority is installed implicitly. The local rehearsal adapter gets a
fresh authority ID on each owner session, so reconnecting cannot silently revive
an old allowance. A fresh owner-approved allowance is needed for new work; saved
jobs and output remain inspectable without funding permission. Hosted callers
must inject #70's authoritative connection-purpose checks, not this local fixture.

## What the allowance means

An allowance permits at most 100 jobs, at most 200 UTF-8 bytes per job and at most
20,000 total input bytes, with expiry within 24 hours. The owner may choose smaller
limits. Capacity and input units are reserved before submission, including across
competing callers. Unknown or failed work does not refund volume; changing a key,
allowance or connection cannot resubmit the same assignment.

These are local work-volume ceilings, **not a monetary billing cap**. A sanitized
`character-cost` header is retained as provider-reported credits where present.
Missing/malformed costs remain unknown, never zero. They do not replenish the
allowance or become verified invoices. A separately authorized live probe must
agree provider account limits/pricing and a permitted cost scope before using a
real key. This implementation has made no live provider call.

Revocation/expiry stop new work, including a request whose account preflight was
already running. They do not erase history or prevent a currently authorized
reader from resolving an already completed job from its captured reply.

## Recovery, data and measurement

The fixed `elevenlabs-tts/v1` recipe uses synchronous TTS, WAV output and provider
logging enabled. A changed recipe needs a separately identified provider/task
configuration and retained old-receipt compatibility. Existing jobs replay their
saved request fingerprint without rebuilding the adapter's current recipe.

Keys stay in adapter memory. Native records retain request hashes and input byte
counts, not submitted text. Validated audio, scoped job/request fingerprints and
normalized metadata stay in owner-private local capture files with mode 0600.
Raw provider error bodies are discarded, including malformed HTTP-200 bodies;
redirects cannot forward credentials. Receipt reads and HTTP bodies are bounded.

Provider logging may retain submitted text and audio. The allowance explicitly
acknowledges text processing and provider history. This is not a zero-retention
or data-residency promise. Private capture is not the shared asset library or a
public media URL. Keep capture roots outside Git; preserve unresolved receipts
until recovery or explicit disposal. No automatic cache eviction is installed.

The local claim and native dispatch marker prohibit another POST after a timeout
or process loss. A captured reply can recover after an application write fails.
If the reply was lost before capture, the job stays unknown; there is no history
guessing, fabricated success or automatic paid retry.

External verification checks the decoded WAV sample rate against the job's frozen
`output_format`, currently `wav_16000`. Its `bounded-wav-parser/v2` attestation
retains `sample_rate_hz: 16000` with the audio hash and duration. The adapter checks
before capture; native recording, cached-reply recovery and private output reads
check again. Wrong-rate audio remains unknown, contributes no success and does
not refund the reservation or trigger another generation request.

The original fake-provider parser/attestation remains v1 with unchanged bytes.
Existing external records and snapshots are not rewritten. External v1
attestations lack sample-rate proof and cannot establish success in a new
snapshot or certify private output under the new verifier. An uncommitted cached
reply can still recover if its decoded rate matches the frozen request, without
a provider call. Use a fresh rehearsal root for the corrected protocol fixture.

Every result remains **rehearsal** evidence with zero participant support. External
rehearsal uses its own measurement version and task-configuration hash, so a voice
or provider recipe change cannot pool different tasks. Missing jobs remain unknown:
funding or account preflight may have failed before admission, so absence does not
prove no request. The original fake-provider version retains its original bytes,
closed-journal no-request rule and snapshot meanings. Neither feeds an allocator
or shared postal/email learner.

## Run the zero-cost protocol check

With Python dependencies installed, from the repository root:

```sh
PYTHONPATH=src python3 -m scripts.rehearse_youtube_demo_provider --root .local/demo-provider-check
PYTHONPATH=src python3 -m scripts.rehearse_youtube_demo_provider --root .local/demo-provider-check --inspect
```

The root must be empty for a new run. The script uses an authored workspace,
stub credential, HTTP replies, reported credit values and PCM test tones, never
an account or real speech. Two stub POSTs consume the two-job allowance. The
second captured reply survives a failed application write and recovers in a fresh
process with no key or provider call. The third request is refused before effects.
Private test-tone output and exact native snapshots reopen through read-only
inspection. This is an engineering conformance check, not a user-facing exercise.

The initial snapshot has `S=1,F=0,U=2,N=3`; recovery creates an explicit correction
with `S=2,F=0,U=1,N=3`. The denied arrival stays unknown and prevents a point rate.
The report sets `genuine_generation_verified=false` and `participant_support=0`.

## Provider references and remaining work

The connector follows the official [create speech API](https://elevenlabs.io/docs/api-reference/text-to-speech/convert),
[workspace identity response](https://elevenlabs.io/docs/api-reference/user/get),
and [request/character-cost header documentation](https://elevenlabs.io/docs/api-reference/introduction),
checked on 29 November 2026. Its fixed route and recipe are tested offline; live
entitlement, model/voice quality, actual billing and provider behavior remain
activation evidence, not results established by fake replies.

Next steps under #133 need an authorized genuine generation probe and its funding
scope, trusted task offering/participant ingress and coverage under #70/#130,
shared asset/delivery integration under #140/#141, and reviewed learning reuse.
No ad spending, publication, deployment or participant collection is added here.
