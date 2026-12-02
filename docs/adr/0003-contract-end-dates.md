# 3. Schedule contractor leavers from the contract end date

## Context
HR often records a contractor's leave late or never: the contract simply ends.

## Decision
When a joiner event carries an end date, the leaver job is scheduled at once for that date.

## Consequences
The ablation without this rule leaves the most accounts open at the end of the run.
