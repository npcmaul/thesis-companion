# Risk Register

| ID | Risk | Impact | Mitigation | Status |
|---|---|---|---|---|
| R-01 | Provider rate limits or outages | Discovery interruption | Timeouts, backoff, bounded retries, partial reports | OPEN |
| R-02 | Incorrect or conflicting metadata | Wrong citations | Preserve provenance and validation status | OPEN |
| R-03 | False duplicate matches | Research record loss | Exact-match automation; fuzzy matches require review | OPEN |
| R-04 | Paywalled or restricted content | Legal/access risk | Legal OA resolution only; explicit unavailable state | OPEN |
| R-05 | Abstract-only output presented as full-text analysis | Evidence integrity failure | Mandatory evidence-level labels | OPEN |
| R-06 | Prompt injection in papers or metadata | Unauthorized actions | Treat all external content as untrusted data | OPEN |
| R-07 | LLM hallucinated citations or quotations | Research integrity failure | Evidence locators and claim validation | OPEN |
| R-08 | Database interruption or corruption | Lost library state | Transactions, backups, recovery tests | OPEN |
| R-09 | Unbounded retries or stalled jobs | Resource exhaustion | Retry budgets, timeouts, kill switch | OPEN |
| R-10 | Agent orchestration overload | Laptop instability | One builder, scoped worktrees, lightweight watcher | OPEN |
| R-11 | Scope expansion | Missed competition deadline | MVP boundaries and owner-approved changes | OPEN |
| R-12 | Demo or fresh-clone setup failure | Judging impact | Rehearsal and clean-environment verification | OPEN |

## Risk review rules

- Assign likelihood and severity before implementation.
- Record evidence and mitigation owner.
- Reassess after a relevant failure or architecture change.
- Critical risks require resolution or explicit owner acceptance.
