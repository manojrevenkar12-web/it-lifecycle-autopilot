# 2. Converge to a desired state instead of running steps

## Context
Per-system scripts fired by HR records stop at the first API error and leave half-done work that someone finds days or
weeks later. Admin APIs throttle (429), are briefly unavailable (5xx) and show new users minutes after creation (404).

## Decision
Each job computes the desired state from HR and the role, reads the actual state, and applies only the difference,
with retries that honour Retry-After and a step store so a crashed job resumes. A nightly reconcile runs the same
convergence for everyone, which also removes expired temporary access and reclaims unused AI seats.

## Consequences
More API calls than scripts, all within rate limits. Drift from console changes is corrected within a day.
