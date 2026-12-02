# SKILLS.md

Repeatable tasks for people and coding agents.

## Add a system (for example Okta or Atlassian)

1. Add its limits to `config/systems.yaml` and, if it holds entitlements, the department lists in `config/company.yaml`.
2. Add it to `SYSTEMS` and `desired()` in `src/ila/world/company.py`.
3. Write a connector in `src/ila/tenants/connectors.py` with `get / list_upns / create / set_enabled / add / remove`,
   mapping HTTP errors through `_raise`. Test it with `httpx.MockTransport` like `tests/test_connectors.py`.
4. Run `ila dev` and check the new system shows up in the scores.

## Add a request type to the Slack agent

1. Add it to `mix` in `config/agent.yaml` (shares must still sum to 1) and its manual minutes in `config/engine.yaml`.
2. Generate it with its ground truth in `agent/requests.py`.
3. Add the rule in `agent/policy.py` and a test in `tests/test_agent.py` for each outcome.

## Change a rule or a rate

Edit `config/`, run `ila dev`, compare with the last dev summary. The held-out run is not repeated: the lock check in CI
fails if `config/` changes after it.

## Refresh the README and dashboard

`ila report && ila snapshot`, then rebuild `ui/` and retake the screenshots in `docs/`.

## Run against a real tenant

Wire the connectors in `api/app.py` in place of the fake tenants, pass `sleep=time.sleep` to the runner, and start with
`POST /v1/reconcile` in a read-only mode (the `unknown_accounts` list) before letting it write.
