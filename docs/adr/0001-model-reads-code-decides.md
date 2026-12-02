# 1. The model reads, code decides

## Context
A model with tools and a careful prompt can resolve most Slack requests, but its rules live in text: it can be talked
out of them, misses who a request is for, and follows instructions hidden in the message.

## Decision
The model only fills a structured parse (intent, entity, for whom, confidence). Identity comes from the Slack user id,
the policy is Python, privileged access needs two approvals, and the person confirms with a button before anything runs.
Low-confidence parses go to the desk.

## Consequences
In the simulation the model acting alone followed injected instructions and reset other people's passwords; the agent
did neither. The cost is a confirm click and a few more desk escalations.
