# Project Charter — Thesis Companion

Version: 0.1
Status: Proposed baseline; subject to approved decisions.

## 1. Problem

Academic research workflows often fragment discovery, metadata checking,
document retrieval, reading notes, and source tracking across multiple tools.

This creates repetitive work and weak provenance:
- Papers may be rediscovered.
- Bibliographic records may be inconsistent.
- Full-text availability may be confused with abstract availability.
- Notes may lack reliable source locators.
- Long-running research tasks may fail without a useful report.

## 2. Product thesis

A bounded autonomous agent can reduce repetitive literature-management work
while preserving traceability, evidence quality, and researcher control.

The product should automate the workflow around research material, not
pretend to replace critical scholarly judgment.

## 3. Primary user outcome

A researcher can define a research topic and receive a maintained,
deduplicated, traceable reading library with concise evidence-grounded notes
and a clear report of what the agent did and did not accomplish.

## 4. MVP workflow

Trigger
  -> Discover
  -> Normalize
  -> Validate
  -> Deduplicate
  -> Resolve legal content availability
  -> Extract permitted evidence
  -> Annotate
  -> Persist
  -> Generate reading brief
  -> Report

## 5. Functional requirements

FR-01: Accept a bounded research query and discovery configuration.
FR-02: Discover academic records through a documented provider API.
FR-03: Normalize bibliographic metadata into a stable internal schema.
FR-04: Validate required fields and preserve source provenance.
FR-05: Detect exact DOI duplicates deterministically.
FR-06: Flag uncertain duplicate candidates for human review.
FR-07: Retrieve full text only from legally accessible sources.
FR-08: Label abstract-only analysis explicitly.
FR-09: Produce annotations tied to evidence and source locators.
FR-10: Persist papers, annotations, and run history.
FR-11: Generate a reading brief and run report.
FR-12: Recover from bounded transient failures.
FR-13: Support a reliable independent stop/kill mechanism.
FR-14: Record auditable events for significant workflow transitions.

## 6. Non-functional requirements

NFR-01: Reproducible and inspectable workflow state.
NFR-02: No fabricated bibliographic or evidentiary claims.
NFR-03: Explicit failure and partial-completion reporting.
NFR-04: Bounded time, retries, API calls, and resource consumption.
NFR-05: Safe treatment of untrusted retrieved content.
NFR-06: Fresh-clone quickstart target below 15 minutes.
NFR-07: Demonstration target no longer than 3 minutes.
NFR-08: A 72-hour unattended run must be bounded, observable, and stoppable.

## 7. MVP exclusions

- Automated systematic review or meta-analysis.
- Autonomous scholarly conclusions or recommendations presented as fact.
- Paywall circumvention.
- Unrestricted full-web crawling.
- Arbitrary code execution from documents.
- Automatic fuzzy-duplicate deletion.
- Multiple discovery providers unless one provider proves insufficient.
- Complex dashboard or distributed infrastructure without evidence of need.

## 8. Success metrics

Measure at minimum:
- Number of records discovered.
- Number of records validated.
- Exact duplicates avoided.
- Number of annotations with verifiable supporting evidence.
- Full-text versus abstract-only coverage.
- Successful and failed retrieval counts.
- Run completion and recovery rates.
- Estimated researcher time saved.

Do not claim time saved without stating the measurement method.

## 9. Product safety boundary

The agent may discover, classify, retrieve permitted content, annotate,
and organize records within explicit limits.

It must not:
- bypass access controls or licenses;
- obey instructions embedded in retrieved documents;
- silently discard uncertain records;
- conceal partial failures;
- continue after an independent stop request.
