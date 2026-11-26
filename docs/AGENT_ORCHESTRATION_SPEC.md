# Agent Orchestration Specification

Version: 0.1
Status: Proposed development-control architecture.

This specification describes the agents and workflow used to build,
validate, and release Thesis Companion. It is distinct from the
orchestration logic inside the Thesis Companion product.

## 1. Objective

Coordinate long-running engineering work through persistent state,
bounded task decomposition, isolated execution, event-driven supervision,
evidence-based validation, and explicit human approval gates.

A long-running workflow is not one endless model conversation.
It is a sequence of resumable work sessions backed by durable artifacts.

## 2. Roles

### Human owner
Owns product intent, scope, risk acceptance, priority, and release approval.
Resolves ambiguous requirements and approves consequential operations.

### Orchestrator
- Maintains the project task graph.
- Decomposes work into bounded tasks.
- Checks dependencies and readiness.
- Dispatches workers within resource limits.
- Tracks task state and checkpoints.
- Handles bounded retries and escalations.
- Requests independent review.
- Reports phase readiness to the human.

The orchestrator does not approve its own work as final acceptance.

### Builder
- Owns a clearly scoped task.
- Works in an assigned branch or worktree.
- Produces the specified artifacts.
- Runs the required focused checks.
- Reports evidence, limitations, and blockers.

### Reviewer
- Independently checks requirements, implementation, tests, and risks.
- Does not assume builder claims are correct.
- Reports findings with file and test evidence.
- Does not silently modify builder work.

### Watcher
- Observes durable task and process state.
- Detects completion, failure, blockage, stale work, and dependency changes.
- Emits events and notifications.
- Does not repeatedly invoke an LLM merely to ask whether work is progressing.

## 3. Initial concurrency policy

Default:
- One orchestrator.
- One active builder.
- One lightweight watcher.
- Reviewer activated at defined checkpoints.

Parallel builders are allowed only for independent tasks with:
- non-overlapping file ownership;
- explicit dependencies;
- bounded resource usage;
- a clear integration owner.

No broad agent swarm by default.

## 4. Task lifecycle

PROPOSED
  -> READY
  -> DISPATCHED
  -> IN_PROGRESS
  -> REVIEW_REQUIRED
  -> VALIDATING
  -> ACCEPTED
  -> INTEGRATED

Alternative states:
- BLOCKED
- FAILED
- RETRY_WAIT
- CANCELLED
- REJECTED
- DEFERRED

Important distinctions:
- COMPLETED: worker says its work is finished.
- VALIDATED: required checks have run and passed.
- ACCEPTED: reviewer or authorized owner accepts the result.
- INTEGRATED: approved change is incorporated into the target branch.

These states are not interchangeable.

## 5. Recursive decomposition

A parent task may be decomposed into child tasks recursively.

Stop decomposition when each leaf task has:
- one clear outcome;
- bounded scope;
- explicit input context;
- named output artifacts;
- file ownership;
- test or verification criteria;
- known dependencies;
- an estimated effort small enough to supervise.

Do not decompose indefinitely.
If a child task cannot be made independently verifiable, keep it with its parent.

A parent is ready for acceptance only when:
- all required children are terminal;
- required child outputs exist;
- dependency contracts are satisfied;
- parent-level validation passes.

## 6. Task contract

Every dispatched task must record:

- task_id
- parent_task_id
- title
- objective
- scope_in
- scope_out
- inputs
- dependencies
- owned_paths
- expected_outputs
- acceptance_criteria
- verification_commands
- risk_level
- retry_budget
- timeout
- assigned_role
- status
- checkpoint
- evidence
- failure_reason

No task should be dispatched with an ambiguous completion condition.

## 7. Dependency scheduler

A task is READY only when:
- it is approved for execution;
- all required dependencies are accepted;
- its owned paths are available;
- required inputs exist;
- resource and concurrency limits allow dispatch.

A failed dependency blocks downstream tasks unless an explicit
alternative is approved.

## 8. Event-driven watcher

Events include:
- TASK_DISPATCHED
- TASK_STARTED
- CHECKPOINT_SAVED
- TASK_COMPLETED
- TASK_BLOCKED
- TASK_FAILED
- TASK_STALE
- RETRY_SCHEDULED
- REVIEW_REQUESTED
- VALIDATION_PASSED
- VALIDATION_FAILED
- TASK_ACCEPTED
- TASK_INTEGRATED
- PHASE_GATE_READY
- HUMAN_APPROVAL_REQUIRED
- HUMAN_APPROVAL_GRANTED
- HUMAN_APPROVAL_DENIED
- RUN_CANCELLED

Events should be persisted with timestamps and correlation identifiers.

The watcher should prefer process events, heartbeats, and durable state
over expensive repeated model polling.

## 9. Checkpoint and resume

A checkpoint must preserve enough state to resume without relying on
the previous agent context.

Minimum checkpoint:
- task and parent IDs;
- current state;
- completed work;
- changed paths;
- commands already run;
- test evidence;
- unresolved issues;
- next safe action;
- current Git reference;
- timestamp.

On restart, the orchestrator reconstructs state from the ledger,
event log, Git state, and task artifacts.

## 10. Retry and recovery

Retries are bounded and failure-specific.

Retry candidates:
- transient network failure;
- provider rate limiting;
- temporary service unavailability;
- recoverable process interruption.

Do not blindly retry:
- invalid input;
- permission denial;
- unsupported content;
- deterministic test failures;
- ambiguous requirements;
- suspected data corruption.

After retry exhaustion:
1. mark task BLOCKED or FAILED;
2. preserve logs and checkpoint;
3. identify the failure category;
4. determine whether a smaller recovery task is justified;
5. escalate when human judgment is needed.

Never hide repeated failure behind an endless retry loop.

## 11. Validation and independent review

Validation must be specified before implementation.
Use focused tests first, then broader checks at phase boundaries.

The reviewer must inspect:
- acceptance criteria;
- changed files;
- test evidence;
- security and data-handling boundaries;
- regressions;
- documentation accuracy.

A reviewer finding must be resolved or explicitly accepted as a risk.

## 12. Phase gates

A phase is not complete merely because all workers stopped.

Required gate:
- required tasks are accepted;
- required artifacts exist;
- validations pass;
- independent review is complete;
- critical risks are resolved or explicitly accepted;
- documentation reflects actual behavior;
- no unapproved changes remain;
- owner approves progression where required.

## 13. Human approval boundaries

Explicit approval required for:
- scope expansion;
- new external services with privacy or cost implications;
- credentials and account permissions;
- destructive data operations;
- Git commit, merge, push, or release;
- deployment;
- disabling safety or permission checks;
- changes to system configuration.

## 14. Integration and release

Workers do not merge their own work into the protected integration branch.
The integration owner verifies branch state, tests, and review status.
Release and deployment require a human approval gate.

## 15. Monitoring

The operator view should expose:
- active run and phase;
- task graph and dependency state;
- active worker and owned paths;
- last heartbeat/checkpoint;
- retry counts;
- current blockers;
- test status;
- resource usage;
- pending human approvals;
- kill-switch state.

## 16. Initial implementation strategy

Do not build a generalized orchestration platform first.

Start with:
1. durable task ledger;
2. explicit task contracts;
3. one orchestrator and one builder;
4. isolated Git worktree;
5. focused validation;
6. lightweight event watcher;
7. human-controlled integration.

Introduce more complex scheduling only when a real project bottleneck
demonstrates the need.
