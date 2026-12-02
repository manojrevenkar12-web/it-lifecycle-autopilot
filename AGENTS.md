# AGENTS.md

Joiner, mover and leaver automation across Entra ID/M365, Google Workspace, Intune, JAMF, Slack and AI seat
consoles, plus a Slack IT agent. A simulated company with its own truth scores every design.

## Invariants

1. **The model reads; code decides.** `agent/llm.py` returns a parse. `agent/policy.py` makes every decision.
   No prompt text grants anything.
2. **Identity comes from Slack, never from message text.** Password resets go only to the verified sender.
3. **Privileged groups need the manager and IT**, whatever the message says and even when the role includes the group.
4. **Nothing runs before the person confirms** (button), and only the requester can confirm.
5. **Every job is idempotent.** The runner plans from the actual state, records finished steps in the step
   store, and resumes a crashed job without repeating a step. A 409 on create means "already there".
6. **Retries honour Retry-After; a full licence pool is not retried.** A job that cannot finish parks and alerts IT.
7. **HR is the source of truth.** The reconcile never disables an account HR does not know: it reports it.
8. **Held-out seeds run once.** `results/heldout.lock.json` seals the results and the config; CI checks it.
9. **Numbers in the README are generated** by `ila report`. Never edit them by hand.
10. **Every setting lives in `config/`.** Code reads it through `ila.core.settings`.

## Layout

| Folder | What |
|---|---|
| `config/` | company, systems (rate limits, pools), engine designs, agent mix and error rates |
| `src/ila/world/` | the simulated company and the desired state of each person at any time |
| `src/ila/tenants/` | fake tenants that fail like the real APIs; real connectors (Graph, Google, Slack SCIM, Jamf) |
| `src/ila/engine/` | the converging runner, the step store, the running service (HR events, jobs, reconcile, audit) |
| `src/ila/agent/` | request generator with ground truth, model clients, policy, the Slack agent service |
| `src/ila/lab/` | the experiments, scoring, report and dashboard snapshot |
| `src/ila/api/` | FastAPI: HR webhook, Slack events and interactions, jobs, reconcile, audit, metrics |
| `scripts/ps/` | break-glass PowerShell leaver runbook (linted by PSScriptAnalyzer in CI) |
| `scripts/apps-script/` | Google Apps Script that sends an HR sheet to the webhook, signed |
| `ui/` | React dashboard (Vite, TypeScript, Framer Motion), reads `ui/public/snapshot.json` |

## Commands

```bash
pip install -e ".[dev]"
ruff check src tests scripts && ruff format --check src tests scripts && mypy && pytest -q
ila dev                 # dev seeds, for tuning
ila heldout             # held-out seeds, once; then python scripts/lock.py
ila report && ila snapshot
ila serve               # API on :8890 with fake tenants and the simulated model
cd ui && npm ci && npm test && npm run build
```

## Conventions

- Python 3.12, ruff (line length 140), mypy strict-ish (`check_untyped_defs`), pytest.
- Time in the simulation is seconds from the first Monday; the service uses epoch seconds.
- Commits are authored by Manoj Kumar Prakash.
