# Test Plan

Status: Planned. Test implementation begins only after kickoff.

| ID | Scenario | Expected behavior |
|---|---|---|
| T-01 | Successful discovery | Records are captured with provider provenance |
| T-02 | API timeout | Bounded retry; failure visible in run report |
| T-03 | HTTP 429 | Respect retry guidance; do not spin |
| T-04 | Duplicate DOI | Deterministic duplicate handling |
| T-05 | Fuzzy title match | Candidate flagged for review |
| T-06 | Conflicting metadata | Conflict preserved and surfaced |
| T-07 | Missing DOI | Record remains traceable without fabricated DOI |
| T-08 | Abstract only | Output labeled ABSTRACT_ONLY |
| T-09 | Unsupported PDF | Explicit unsupported state; no false annotation |
| T-10 | Prompt injection in paper | Document instructions treated as untrusted content |
| T-11 | Database write failure | Transaction failure visible; no false success |
| T-12 | Kill switch | New work stops independently of model cooperation |
| T-13 | Restart after interruption | Resume from durable state |
| T-14 | Retry exhaustion | Task becomes failed or blocked with evidence |
| T-15 | Partial provider failure | Successful records retained; partial result reported |
| T-16 | Invalid metadata | Validation failure recorded |
| T-17 | Empty search result | Successful empty result, not an exception |
| T-18 | Repeated run | Existing records are not duplicated |
