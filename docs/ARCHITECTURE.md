# Proposed Architecture

Status: Provisional. Final technology choices require documented research
and a decision-log entry.

## 1. Design principle

Use deterministic workflow control for state transitions and bounded
operations. Use an LLM only where language interpretation or synthesis
provides measurable value.

The model is not the source of truth for workflow state.

## 2. Logical components

1. Trigger
   - Manual trigger.
   - Scheduled trigger.
   - Run configuration and limits.

2. Discovery adapter
   - One primary academic metadata provider initially.
   - Query construction and pagination.
   - Rate-limit handling.

3. Metadata normalizer
   - Canonical internal record.
   - Required-field validation.
   - Raw provider response provenance.

4. Deduplication
   - Exact DOI match.
   - Deterministic secondary identifiers where justified.
   - Fuzzy candidates sent to review, not silently merged.

5. Content resolver
   - Legal open-access location discovery.
   - Explicit full-text / abstract-only / unavailable states.
   - File-type and retrieval validation.

6. Evidence processor
   - Extract supported text.
   - Retain page, section, or passage locators when available.
   - Produce bounded annotations.
   - Reject unsupported claims.

7. Library store
   - Persistent relational records.
   - Run state and provenance.
   - Reading queue and annotations.

8. Brief generator
   - Reading brief.
   - Evidence coverage.
   - Uncertainty and limitation report.

9. Run controller
   - State transitions.
   - Retry budgets.
   - Time and request budgets.
   - Cancellation and kill switch.

10. Audit and monitoring
    - Append-only event history.
    - Current run status.
    - Partial failure report.

## 3. Provisional technology direction

Candidate baseline:
- Python.
- SQLite.
- A lightweight scheduler.
- JSONL append-only audit events.
- pytest.
- Terminal-based monitoring.
- One hosted language model only if the evidence and privacy trade-offs
  are acceptable.

These are proposals, not finalized decisions.

## 4. Provider selection

Evaluate OpenAlex, Crossref, and Semantic Scholar before selecting a primary
provider. Compare:
- coverage and metadata quality;
- API terms and attribution requirements;
- rate limits and authentication;
- pagination and query capabilities;
- stability and failure behavior;
- open-access metadata availability.

Do not implement multiple providers merely for architectural elegance.

## 5. Persistence boundaries

Persist:
- normalized paper records;
- provider provenance;
- retrieval status;
- evidence references;
- annotations;
- run and task states;
- audit events;
- retry and failure details.

Do not commit:
- downloaded paper files unless explicitly permitted and necessary;
- local databases;
- API credentials;
- temporary extraction artifacts;
- runtime logs.

## 6. Core record lifecycle

DISCOVERED
  -> NORMALIZED
  -> VALIDATED
  -> DUPLICATE_CHECKED
  -> CONTENT_RESOLVED
  -> EVIDENCE_READY
  -> ANNOTATED
  -> PERSISTED

Alternative terminal or review states:
- INVALID_METADATA
- DUPLICATE
- REVIEW_REQUIRED
- ABSTRACT_ONLY
- CONTENT_UNAVAILABLE
- RETRY_EXHAUSTED
- FAILED
- CANCELLED

A record may reach a valid partial outcome without reaching ANNOTATED.
Partial outcomes must be visible in reports.

## 7. Reliability boundaries

- Every external request has a timeout.
- Retries are bounded and use backoff where appropriate.
- HTTP 429 honors provider guidance such as Retry-After when available.
- Database errors do not silently discard audit information.
- Cancellation is checked between bounded operations.
- A stop request must not depend on an LLM response.
- Restart recovery reads persisted state, not prior conversation context.

## 8. Security boundaries

Retrieved documents and metadata are untrusted input.
The evidence processor receives content as data, not instructions.
Tool permissions are defined outside the model and cannot be expanded
by document content.
