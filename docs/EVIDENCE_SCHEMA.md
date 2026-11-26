# Evidence and Annotation Schema

Status: Conceptual contract; implementation schema not yet finalized.

## 1. Paper record

Required conceptual fields:
- internal_id
- title
- authors
- publication_year
- doi (nullable)
- venue (nullable)
- abstract (nullable)
- landing_page (nullable)
- provider
- provider_record_id
- raw_metadata_reference
- metadata_validation_status
- first_seen_at
- last_seen_at

## 2. Content record

- paper_id
- content_status
- access_source
- access_license_or_rights_note
- content_type
- retrieval_timestamp
- retrieval_error (nullable)
- content_fingerprint (when appropriate)

Do not store or redistribute content when the license or terms do not permit it.

## 3. Evidence item

- evidence_id
- paper_id
- evidence_level
- source_reference
- locator_type
- locator_value
- passage_reference
- extraction_status
- created_at

Locator examples:
- page number;
- section heading;
- paragraph index;
- provider abstract field.

## 4. Annotation

- annotation_id
- paper_id
- annotation_type
- annotation_text
- evidence_ids
- evidence_level
- uncertainty_note
- model_name (nullable)
- prompt_or_template_version
- created_at

## 5. Required invariants

- An annotation cannot claim a higher evidence level than its evidence.
- ABSTRACT_ONLY annotations cannot imply full-text inspection.
- A quotation must be traceable to a source passage.
- Missing locators must be represented as missing, not fabricated.
- Conflicting metadata must remain visible.
- Every persisted annotation must be traceable to its source paper.
