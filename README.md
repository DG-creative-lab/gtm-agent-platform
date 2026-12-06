# Direct Acquisition Agent

An agent-led workspace for preparing direct acquisition, reviewing exact content and using explicit outcomes to inform the next experiment.

This repository supports company and campaign intake, contextual email, human-assisted call journeys and retained postal simulations. Knowledge, conversations, review, model funding and recovery stay in one modular monolith. The GitHub repository is still named `gtm-agent-platform`; Python uses `acquisition`.

The product is in development. Local authored workflows and bounded API/CLI capabilities are available. Real CRM activation, email delivery, calls and the complete authenticated hosted workspace require separate implementation and acceptance. Advertising and commerce are outside this repository's product scope. The independent YouTube application continues separately; see [source retirement and history](docs/youtube-migration-plan.md).

Built by Dessi Georgieva.

## What you can try

- Save Company & brief revisions and review selected source assertions.
- Prepare a synthetic email batch from reviewed intake, approve its exact subject and export JSON.
- Rehearse the fictional Fielddesk email and human-call journey from chat.
- Inspect operator-attested postal/email outcomes and separate advisory learning.
- Reopen retained postal simulations with their original review and recovery contracts.

Offline workflows need no provider key. Selected planning and copy workflows use explicitly permitted, bounded OpenRouter calls. Connecting a model grants no approval or delivery authority. The application sends no mail and makes no calls. Synthetic contacts, fixture generation and operator-attested reports remain labeled.

## Try it locally

Requires Python 3.14+, Node 22.12+ and pnpm 10.33+ on macOS or Linux.

```sh
git clone https://github.com/DG-creative-lab/gtm-agent-platform.git
cd gtm-agent-platform
make workspace
```

Open [the local workspace](http://127.0.0.1:8768/). Start with **Company & brief** or the fictional **offline example**. Follow [reviewed intake email preparation](docs/intake-email-preparation.md) or [conversational sequences](docs/conversational-sequences.md). The [postal user guide](docs/user-guide.md) describes the older fixed-product compatibility flow.

The Python process serves the UI and API from one origin. Stop with Ctrl+C. It is loopback-only, with one active worker per workspace root. To use another root or port:

```sh
make workspace WORKSPACE_PORT=8769 WORKSPACE_ROOT=.local/another-workspace
```

[Local operations](docs/workspace.md) covers model connections, startup and recovery. Keys stay server-side; paid calls require explicit consent and funding.

## Engineering and operating contracts

[Product scope](docs/product.md), [documentation index](docs/index.md), [architecture](docs/architecture.md), [direct acquisition map](docs/gtm-platform-map.md) and [validation](docs/validation.md) distinguish installed behavior from proposals and historical evidence.

Python owns identity, authority, task state, inference reservations and learning. React presents the same commands. `bootstrap.py` wires narrow ports to adapters. Run `make test`, `make arch-check`, `make boundary-check` and `make interface-check` for integrated changes.
