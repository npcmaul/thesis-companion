# Competition Runbook

Status: Draft. Reconcile against the latest official competition brief
and Trap Pack before kickoff.

## 1. Time boundary

Official schedule currently recorded in project context:
- Kickoff: 2026-11-27 18:00 UTC
- Deadline: 2026-11-30 18:00 UTC
- Duration: 72 hours

Indonesia WIB (UTC+7):
- Kickoff: 2026-11-28 01:00 WIB
- Deadline: 2026-12-01 01:00 WIB

Verify the official event page before relying on these times.

## 2. Competition constraints

Current planning assumptions:
- Public repository.
- OSI-approved open-source license.
- Demonstration no longer than 3 minutes.
- Fresh-clone quickstart under 15 minutes.
- Trap Pack execution after kickoff.
- 72-hour unattended agent run.
- No unsafe or unauthorized actions.

Official rules take precedence over this draft.

## 3. Priority order

1. A working end-to-end core workflow.
2. Correct evidence and metadata provenance.
3. Reliability under expected failures.
4. Safe unattended execution and independent stop.
5. Clear quickstart.
6. Reproducible demo.
7. Additional polish only if time remains.

## 4. Suggested execution phases

### Phase A — Foundation
- Confirm event rules and Trap Pack.
- Freeze MVP scope.
- Select primary provider and stack.
- Establish task ledger and test plan.

### Phase B — Vertical slice
- Discover a small set of records.
- Normalize and validate metadata.
- Deduplicate.
- Resolve legal content availability.
- Persist records.
- Produce a useful report.

### Phase C — Evidence and reliability
- Evidence-bounded annotation.
- Abstract-only labeling.
- Audit history.
- Retry and recovery.
- Cancellation and kill switch.

### Phase D — Trap Pack and hardening
- Execute every required trap.
- Preserve failure evidence.
- Fix critical defects.
- Re-run regression tests.

### Phase E — Release readiness
- Verify fresh-clone quickstart.
- Rehearse three-minute demo.
- Check repository hygiene and license.
- Review public documentation.
- Obtain human release approval.

## 5. Demo narrative

The demo should show one complete, understandable workflow:
1. Define a research topic.
2. Trigger discovery.
3. Show normalized records and duplicate handling.
4. Show legal content availability.
5. Show an evidence-grounded annotation.
6. Show persistent library and reading brief.
7. Show audit/report and a bounded failure or recovery.

Do not demonstrate features that are not implemented and verified.

## 6. Unattended run safety

- Explicit run duration and request limits.
- Bounded retries.
- Independent kill switch.
- Persistent state and audit trail.
- No autonomous Git push or deployment.
- No unrestricted shell or network permissions.
- Human escalation for ambiguous or consequential decisions.
- Clear terminal report on completion, cancellation, or failure.
