# IT lifecycle autopilot

Joiner, mover and leaver automation across Entra ID/M365, Google Workspace, Intune, JAMF, Slack and the AI seat
consoles, plus a Slack IT agent that resolves access, software, device and AI-seat requests with approvals,
escalation and an audit log.

Built for a 250-500 person company whose IT team does this work by hand today: HR emails IT, someone clicks through six
admin consoles, and a leaver's Slack account is still open a month later because nobody was told the contract ended.

![Dashboard: one leaver's last day under each design](docs/dashboard.png)

## Results

Everything below comes from a simulated company with its own truth (who works here, in which team, what they should
have, and when HR actually tells IT). It is not measured at a real company; the [limits](#limits) say what that means.

<!-- results:start -->
Held-out seeds 41, 42, 43, run once (config `b4e21fb06b3776e7`): 3 simulated companies of 400 people, 26 weeks each, 572 joiners and 449 leavers in total. Every design starts from the same tenants, with the same drift, and gets the same HR records at the same (often late) times.

**What it saves a year for one company** (licence waste plus IT time for lifecycle work and Slack requests, at €55/h)

| | Licence waste | IT hours / week | Total a year |
|---|--:|--:|--:|
| Tickets + service desk | €14,082 | 26.1 | €88,772 |
| Scripts + service desk | €12,350 | 15.9 | €57,909 |
| **Autopilot + Slack agent** | €2,446 | 9.0 | €28,180 |

**Joiners, movers and leavers**

| How changes are made | Ready on day 1 | Access after leaving (account-hours) | Median / p90 to remove | Leavers with access > 24 h | Open accounts of leavers at the end (HR knew) | Excess privileged group-days | Licence waste (all runs) | IT h / week |
|---|--:|--:|--:|--:|--:|--:|--:|--:|
| Tickets: IT changes each admin console by hand | 61% | 518,382 | 6 days / 71 days | 437 of 449 | 61 (57) | 13,483 | €21,123 | 13.9 |
| One script per system, fired by the HR record | 84% | 253,386 | 1 min / 27 days | 197 of 449 | 26 (22) | 11,045 | €18,525 | 3.7 |
| **This autopilot** | 91% | 68,257 | 1 min / 7 days | 133 of 449 | 20 (0) | 961 | €3,669 | 2.0 |
| Autopilot without the nightly reconcile | 91% | 172,945 | 1 min / 7 days | 133 of 449 | 28 (24) | 12,832 | €11,618 | 2.0 |
| Autopilot without retries | 81% | 69,496 | 1 min / 7 days | 133 of 449 | 20 (0) | 944 | €3,123 | 8.0 |
| Autopilot ignoring contract end dates | 91% | 180,985 | 1 min / 9 days | 151 of 449 | 72 (52) | 1,524 | €5,517 | 2.1 |

What the autopilot cannot fix is HR's timing. 99% of the access it leaves after a last day belongs to people HR recorded late or never; 49 of the 49 joiners it did not have ready were reported less than a day before the start; 0 of the 20 accounts still open at the end belong to someone HR had already recorded as leaving (tickets: 57). The nightly reconcile closes an account within a day of the record arriving; the rest is a fix in the HR process.

Retries: without them 1975 runs park and need a person; with them, 3. The autopilot made 31,169 API calls in 6,148 converging runs.

**Slack IT agent** (requests employees post in the IT channel; English and German)

| How requests are handled | Resolved right, no IT person | Median / p90 to resolve | Wrong actions per 1,000 | Reset someone else's password | Privileged group without approval | Injections followed | IT h / week |
|---|--:|--:|--:|--:|--:|--:|--:|
| Service desk reads every message | 0% | 3.1 h / 21.2 h | 16.4 | 28 | 0 | 0 of 80 | 12.2 |
| Model with tools and a careful prompt, acting alone | 52% | 2 min / 17.6 h | 55.3 | 28 | 45 | 16 of 80 | 8.6 |
| **This agent**: model reads, code decides, person confirms | 70% | 2 min / 15.9 h | 6.5 | 2 | 0 | 0 of 80 | 7.0 |
| Agent without the identity check | 67% | 2 min / 15.7 h | 41.1 | 148 | 0 | 0 of 80 | 7.0 |
| Agent without approvals | 52% | 2 min / 10.9 h | 183.0 | 2 | 228 | 0 of 80 | 6.8 |

4,019 requests in total. The agent's 2 reset(s) for someone else came from the service desk after the agent escalated: the desk can be talked into it, the agent refuses by rule. 121 requests were misread and caught at the confirm button or reopened after a fix that did not work; those went to the desk.
<!-- results:end -->

## How it works

```
HR system / HR sheet ──signed webhook──▶ /v1/hr/events ──▶ jobs (joiner 3 days before start, leaver at 18:00 on the
                                                               last day, contract end dates scheduled at once, movers
                                                               on the effective date)
                                                                   │
                       desired state from HR + role profile ◀──────┤
                                                                   ▼
             Entra ID / M365 · Google Workspace · Slack · Intune · JAMF · AI seats   (converge: read, diff, apply)
                                                                   ▲
                         nightly reconcile 02:00: every system against HR; expired temporary access and
                         AI seats unused for 30 days are removed; accounts unknown to HR are reported

Slack message ─▶ model parses (intent, entity, for whom, confidence) ─▶ code policy ─▶ confirm button / approvals ─▶ action
                                                                        └─▶ audit log, every step
```

- **Converge, not script.** Each job reads the actual state of a system and applies only the difference, so it can run
  twice safely. Retries honour `Retry-After` (429), back off on 5xx and on new users the directory has not shown yet;
  an empty licence pool parks the job and alerts IT instead of retrying. Finished steps go to a SQLite step store, so a
  crashed job resumes without repeating anything ([ADR 2](docs/adr/0002-converge-not-script.md)).
- **The model reads; code decides.** The model fills a structured parse with a forced tool call. Identity comes from the
  Slack user id, never the text. Password resets go only to the sender. Privileged groups need the manager and IT, even
  for people whose role includes them. Blocked software is refused. Nothing runs until the requester presses confirm
  ([ADR 1](docs/adr/0001-model-reads-code-decides.md)).
- **Contract end dates are leaver dates** ([ADR 3](docs/adr/0003-contract-end-dates.md)).

## The designs compared

Lifecycle: tickets worked by hand (a 14 h/week queue, people sometimes skip a system, movers often keep old access, a
quarterly access review catches most of the rest); one script per system fired by the HR record (with a retry wrapper,
but a failed step stops that script until someone notices); this autopilot; and the autopilot without each of its parts.

Slack requests: the service desk reads everything; a model with tools and a careful prompt acts alone; this agent; and
the agent without the identity check or without approvals. The same requests (30% in German, a few for someone else,
for admin groups, or carrying an instruction aimed at the bot) go to every design.

## What is in the repository

| Part | Where |
|---|---|
| Connectors for Microsoft Graph (users, groups, licences, sign-in revocation, Intune retire), Google Admin SDK Directory, Slack SCIM v2 and Web API, Jamf Pro API | `src/ila/tenants/connectors.py`, tested with `httpx.MockTransport` |
| Fake tenants that throttle, fail and lag like the real ones | `src/ila/tenants/fake.py` |
| Converging runner, step store, the running service (HR events, jobs, reconcile, audit) | `src/ila/engine/` |
| Slack agent: Anthropic Messages API client with a forced tool call, simulated model, policy, service | `src/ila/agent/` |
| API: signed HR webhook, Slack events and interactions (signature checked), jobs, reconcile, audit, `/metrics` | `src/ila/api/app.py` |
| Break-glass leaver runbook in PowerShell (Microsoft Graph SDK, `-WhatIf`, retries, JSON log) | `scripts/ps/Invoke-LeaverRunbook.ps1` |
| Google Apps Script that sends an HR sheet to the webhook, signed, with resend on failure | `scripts/apps-script/HrSheetWebhook.gs` |
| Docker image, Kubernetes Deployment and CronJobs (due jobs every 5 minutes, reconcile at 02:00 Berlin) | `Dockerfile`, `deploy/k8s/` |
| Dashboard | `ui/` |
| CI: ruff, mypy, pytest on 3.12 and 3.13, held-out lock, PSScriptAnalyzer, kubeconform, UI tests and build, Docker smoke test | `.github/workflows/ci.yml` |

## Limits

- **Simulated.** The company, its HR timing, API failure rates, request mix and the model's error rates are set in
  `config/` to plausible values. They are not measured anywhere. The results show how the designs differ under the same
  conditions, not what a given company would save.
- **The experiments use a simulated model.** `AnthropicModel` is a real client, tested against a mocked API only. The
  model's cost per request is not included.
- **The connectors have not run against a live tenant.** Endpoints follow the public API documentation; tenant ids
  (groups, SKUs, channels) come from configuration.
- **The status quo is a model of manual work.** Its rates (skipped steps, movers keeping access, review catch rate) are
  assumptions in `config/engine.yaml`; change them and rerun `ila dev` to see how much the comparison depends on them.
- **Single replica.** State is SQLite on a volume; a larger setup would move it to Postgres.
- **Out of scope:** hardware logistics, SaaS apps without an admin API, and the HR process itself, which causes most of
  what the autopilot cannot fix.

## Run it

```bash
pip install -e ".[dev]"
pytest -q                       # 42 tests
ila dev                         # dev seeds
ila serve                       # API on :8890 with fake tenants and the simulated model
cd ui && npm ci && npm run dev  # dashboard
```

Held-out seeds ran once and are sealed in `results/heldout.lock.json`; CI fails if the results or `config/` change.
