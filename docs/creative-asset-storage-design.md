# Shared creative asset storage design

Proposed direct-acquisition support, 5 December 2026. No asset library or hosted file-delivery adapter is installed by this design. Shared asset issues #140/#141 remain independent of the retired advertising migration. The [earlier detailed proposal](https://github.com/DG-creative-lab/gtm-agent-platform/blob/6bdf118bc69534ca1debd0d39f01f37d567ad9ad/docs/creative-asset-storage-design.md) remains useful historical discussion.

`creative` should own versioned asset identity and catalogue rules through narrow public contracts. Local/remote file adapters implement byte storage. SQL stores metadata and references, not provider credentials. `bootstrap.py` alone selects concrete adapters. Do not move business rules into runtime or invent a universal campaign schema.

An asset version binds organization, content digest, media type, size, provenance, permitted use and storage identity. A replacement creates a new version. Campaign content and review subjects select exact versions; changing an asset cannot inherit approval or outcome counts. Asset access does not grant outreach, publication or provider authority.

## Acceptance before installation

- Local file conformance verifies exact bytes/digest, path containment, bounded sizes and truthful missing/corrupt states. Downloads stay bound to the displayed version.
- Catalogue reads/writes and private delivery are organization-scoped. Guessed IDs, revoked access and stale subjects cannot expose private content.
- File creation and catalogue publication have explicit partial-failure/recovery semantics. Failed uploads, uncertain commits and orphan cleanup do not fabricate success or delete referenced history.
- A remote adapter, initially proposed as private Vercel Blob, needs authoritative account/connection scope, cost limits, private delivery, expiry/revocation and fresh-session recovery evidence. Account setup and provisioning remain separate authorized actions.
- Backup, retention and restore preserve referenced versions, approvals and receipts. Source retirement is not data deletion or asset-publication authority.

Reuse supporting metadata and storage contracts across direct email, human-call guidance and retained postal artifacts only when semantics match. Keep workflow-specific rendering, factual qualifications and exact approval in their existing owners. Advertising and commerce assets belong to their independent applications.
