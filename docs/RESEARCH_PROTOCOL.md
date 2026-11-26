# Research Protocol

Version: 0.1
Status: Proposed baseline.

## 1. Purpose

Define a reproducible, bounded process for discovering and organizing
academic literature without overstating evidence.

## 2. Query definition

Each research run should record:
- research question or topic;
- query terms and variants;
- date and time;
- provider and API version when available;
- date range or publication filters;
- pagination and result limits;
- inclusion and exclusion rules.

Do not silently broaden or alter the research question.

## 3. Discovery

Use one selected primary provider initially.
Record provider identifiers and raw metadata provenance.
Respect API terms, rate limits, and attribution requirements.

## 4. Metadata validation

Validate, where available:
- title;
- author list;
- publication year;
- venue or source;
- DOI;
- abstract;
- landing page;
- provider identifier.

Preserve original provider values alongside normalized values.
Do not invent missing metadata.

## 5. Duplicate policy

1. Exact normalized DOI match: deterministic duplicate candidate.
2. Exact provider identifier: provider-scoped identity match.
3. Fuzzy title/author/year similarity: review candidate only.

Do not automatically merge records with conflicting metadata.
Preserve provenance when records are merged after approval.

## 6. Content access

Prefer legally accessible full text.
Record the access route and source.
Do not bypass authentication, paywalls, or license restrictions.

Possible content states:
- FULL_TEXT_AVAILABLE
- ABSTRACT_ONLY
- METADATA_ONLY
- CONTENT_UNAVAILABLE
- RETRIEVAL_FAILED
- UNSUPPORTED_FORMAT

## 7. Evidence levels

Every annotation must identify its evidence level:

- METADATA: bibliographic fields only.
- ABSTRACT: abstract text only.
- FULL_TEXT: retrieved and processed full text.
- HUMAN_SUPPLIED: content explicitly supplied by the researcher.

An abstract-based summary must never be described as a full-text review.

## 8. Annotation requirements

For substantive claims, record:
- paper identifier;
- evidence level;
- source locator when available;
- concise supporting passage or extracted evidence reference;
- generated annotation;
- uncertainty or limitation;
- model/provider metadata where relevant.

Do not fabricate quotations or page numbers.
If a locator is unavailable, state that limitation.

## 9. Quality control

Check:
- metadata consistency;
- duplicate handling;
- evidence-to-claim support;
- correct evidence-level labeling;
- extraction failures;
- unsupported or ambiguous claims.

## 10. Reproducibility

Persist the query configuration, provider, run timestamp, limits,
retrieval outcome, and relevant processing versions.
A future run should be able to explain how a record entered the library.
