# Task Ledger

Status: Planning baseline. No implementation tasks are authorized
before the official kickoff.

| ID | Workstream | Deliverable | Status | Dependency |
|---|---|---|---|---|
| PRE-01 | Governance | Confirm official rules and kickoff constraints | IN_PROGRESS | None |
| PRE-02 | Research | Compare academic metadata providers | PLANNED | PRE-01 |
| PRE-03 | Architecture | Finalize MVP architecture and stack | PLANNED | PRE-02 |
| PRE-04 | Reliability | Define failure and recovery test matrix | PLANNED | PRE-03 |
| PRE-05 | Security | Define prompt-injection and content-access boundaries | PLANNED | PRE-03 |
| PRE-06 | Demo | Define three-minute demo narrative | PLANNED | PRE-03 |
| KICK-01 | Foundation | Create implementation baseline after kickoff | NOT_STARTED | Official kickoff |
| KICK-02 | Core | Implement discovery and metadata normalization | NOT_STARTED | KICK-01 |
| KICK-03 | Core | Implement deduplication and content resolution | NOT_STARTED | KICK-02 |
| KICK-04 | Core | Implement evidence-bounded annotations | NOT_STARTED | KICK-03 |
| KICK-05 | Persistence | Implement library and run history | NOT_STARTED | KICK-02 |
| KICK-06 | Reliability | Implement retry, cancellation, and audit | NOT_STARTED | KICK-02 |
| KICK-07 | Output | Implement reading brief and run report | NOT_STARTED | KICK-04, KICK-05 |
| KICK-08 | Verification | Execute Trap Pack and regression suite | NOT_STARTED | KICK-06, KICK-07 |
| KICK-09 | Release | Quickstart, demo, and release verification | NOT_STARTED | KICK-08 |

## Status definitions

- PLANNED: identified, not yet ready.
- READY: approved and dependencies satisfied.
- IN_PROGRESS: actively being executed.
- BLOCKED: waiting for an explicit dependency or decision.
- COMPLETED: worker reports completion.
- VALIDATED: required checks pass.
- ACCEPTED: authorized reviewer or owner accepts.
- INTEGRATED: approved change is incorporated.
- DEFERRED: intentionally moved out of current scope.
- CANCELLED: no longer required.

Do not mark a task ACCEPTED based only on a worker's completion claim.

## Task dispatch rule

Before execution, each task must have:
- objective;
- scope and exclusions;
- inputs;
- dependencies;
- owned paths;
- expected outputs;
- acceptance criteria;
- verification commands;
- retry budget;
- timeout;
- risk classification.
