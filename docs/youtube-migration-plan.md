# Advertising source retirement and donor history

Scope decision, 5 December 2026: this repository returns to direct acquisition only. The earlier plan to migrate YouTube into a shared GTM product is superseded. The independent [youtube-ad-agent](https://github.com/DG-creative-lab/youtube-ad-agent) continues separately. This change neither modifies that repository nor claims its conditional generation work is delivered.

## Recoverable source

The removal branch starts at donor main `6bdf118bc69534ca1debd0d39f01f37d567ad9ad`. The unmerged `feature/133-demo-provider-admission` candidate is `ee58b7c6934873bdd6847330c1701ccd8c38a223`. Both remote refs were verified before editing, and local `archive/youtube-donor-main-6bdf118` and `archive/youtube-generation-candidate-ee58b7c` refs preserve the commits. No branch/history is pruned or force-rewritten.

Read the [original migration discussion](https://github.com/DG-creative-lab/gtm-agent-platform/blob/6bdf118bc69534ca1debd0d39f01f37d567ad9ad/docs/youtube-migration-plan.md) and [candidate source](https://github.com/DG-creative-lab/gtm-agent-platform/tree/ee58b7c6934873bdd6847330c1701ccd8c38a223). These exact commits remain the donor references; deleting current source does not erase them.

Standalone backports #139 to #144 are delivered according to their target tracker states. [Standalone #145](https://github.com/DG-creative-lab/youtube-ad-agent/issues/145) remains conditional: refresh donor/runtime/provider evidence and accept owner, funding, monetary-admission and hosted authority before implementation. Its fake/test-tone evidence does not establish genuine generation, billing or playable speech quality.

## Source cleanup and retained data

Native advertising domain/application code, execution adapters, workflow factories, routes, UI, bundled media, dedicated fixtures and evaluators are retired. Ordinary workspace startup, Knowledge, Company & brief, approvals, conversations, model sessions, inference recovery, storage and direct email/human-call/postal workflows remain.

The schema-26 SQL and schema validators are retained byte-for-byte in `adapters/sqlite/retired_advertising.py`, with the existing schema-25 preview and schema-27 compatibility ordering. There is no new migration, downgrade, database deletion, receipt deletion, customer-data import or data-retirement operation. Existing immutable journal triggers remain active. Fresh stores still install the published compatibility schema so opening/restore semantics do not fork.

Retired `/api/youtube/*`, `/youtube/*` and `youtube-messages` requests return HTTP 410 after the existing transport guards. They never initialize a provider or recover an advertising operation. Saved advertising conversations can be listed and read with an explicit read-only notice. History includes saved routing follow-ups as well as native journals and user messages; explicit advertising exclusions do not classify ordinary outreach as retired. Background continuation is fenced at scheduling, native worker claim, result commit and inference reservation using original scoped admission or legacy task provenance, with legacy retirement resolvable even when the rebuildable execution index is missing. New campaign review and simulated acceptance are fenced inside their native transactions; exact committed receipt replay remains available. New work and generic follow-ups are blocked; use a new conversation for direct acquisition. Existing direct execution and sequence work can still be stopped without granting new authority. Retained native tasks remain unclaimed by ordinary workers. Historical approval or cached receipts grant no new authority. Inspect original records through retained backups or the pinned donor source in a separate offline copy if native advertising detail is required.

Source retirement is reversible through Git review; it does not authorize rollback over newer data or replay of old effects. Data retention, export/import between repositories and eventual deletion require separate decisions.

## Tracking boundary

The former migration epic #128 and YouTube-specific #133/#134/#144 are historical donor work, not the direct-acquisition build order. Their useful discussion remains; no ambiguous issue is closed or deleted by this patch. #60, #69 to #78, #130/#131 and shared asset #140/#141 retain their independent direct-acquisition acceptance. Source retirement was accepted by merged PR #160 at `c86359c49b1df8355bc2212e3bffe8d7c6d5c3ff`. Current issue state belongs in the tracker; this history does not reopen retired work.
