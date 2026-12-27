# MaternalAI Module 6 Phase 5D-4D
## Clinical Review Lifecycle and Finalization Assessment

Status: assessment only. No application code, models, migrations, frontend files or dependencies were changed for this assessment.

## 1. Executive summary

The current implementation supports a partial human-review foundation:

- Clinical records are created as `draft`.
- Original OCR-derived values, canonical values and reviewed values are stored separately.
- Corrections are persisted through `clinical_review_service.correct_clinical_value()`.
- Correction history is append-only through `CorrectionEvent`.
- Finalized records already reject corrections in the correction service.
- Report ownership and archived-report protection are reused by the correction and clinical-record APIs.

The proposed lifecycle `DRAFT → IN_REVIEW → REVIEWED → FINALIZED` is not yet implemented as a state machine. `ClinicalRecord.status` is currently a free-form string, and there are no transition APIs, status constraints, explicit field-verification persistence, lifecycle-event history, finalized-by attribution or optimistic-concurrency fields.

Phase 5D-4D should begin with explicit product decisions about reviewer authority, verification-status vocabulary and finalization accountability. A small application-only implementation is possible, but a migration is recommended for durable status constraints and audit-quality accountability.

## 2. Existing implementation findings

### ClinicalRecord

Source: `backend/app/models/entities.py`, class `ClinicalRecord`

- Table: `clinical_records`
- Primary key: `id`
- Foreign keys:
  - `report_id → medical_reports.id`, cascade delete
  - `source_ocr_result_id → ocr_results.id`, set null
  - `reviewed_by_user_id → users.id`, set null
- Lifecycle-related fields:
  - `status`, default `draft`
  - `reviewed_by_user_id`
  - `reviewed_at`
  - `created_at`
- Constraints:
  - Unique `(report_id, version)`
  - `version > 0`

There is no `updated_at`, `finalized_by_user_id`, `finalized_at`, lifecycle event table or status check constraint.

### ClinicalValue

`ClinicalValue` preserves separate representations:

- Original extracted value/unit.
- Source OCR text.
- Extraction confidence.
- Canonical numeric/categorical value and unit.
- Human-reviewed value/unit.
- `verification_status`.

The current default verification status is `unverified`. Existing extraction can also produce `missing`. No database enum or check constraint defines allowed verification statuses. There is no verification actor or verification timestamp.

### CorrectionEvent

`CorrectionEvent` is append-only at the service level and stores:

- Clinical value ID.
- Correcting user ID.
- Previous reviewed value/unit.
- New reviewed value/unit.
- Mandatory reason.
- Creation timestamp.

It records corrections, not explicit verification of an unchanged value.

### AuditLog

`AuditLog` stores actor, action, entity type, entity ID, metadata and timestamp. `record_audit_event()` adds the row but does not commit. Review/finalization operations should use identifier- and status-only audit metadata.

### Existing services

Relevant sources:

- `backend/app/services/clinical_record_service.py`
  - `create_clinical_record()` creates a versioned draft from one completed OCR result.
  - It preserves the selected `OCRResult` ID and creates `ClinicalValue` rows.
  - It uses report locking and caller-owned transactions.
- `backend/app/services/clinical_review_service.py`
  - `create_review_state()` and `apply_human_correction()` are pure helpers.
  - `correct_clinical_value()` locks the clinical record, validates a correction, updates reviewed/canonical fields, inserts `CorrectionEvent` and inserts metadata-only audit data.
  - It rejects `finalized` records and currently permits corrections only for `draft`, `in_review` and `reviewed` statuses.
  - It does not commit or roll back.
- `backend/app/services/processing_service.py`
  - Performs technical parsing, supported unit conversion, missing-value detection and consistency checks.
  - It is not a clinical sign-off mechanism.
- `backend/app/services/report_service.py`
  - `get_report()` enforces clinician ownership, administrator access, reviewer denial and archived-report rejection.
- `backend/app/api/clinical_records.py`
  - Exposes clinical-record creation, retrieval, review representation, correction and correction-history APIs.

## 3. Proposed lifecycle state machine

### States

| State | Purpose | Allowed operations | Prohibited operations |
|---|---|---|---|
| `draft` | Persisted extraction and normalization awaiting human review | Read, begin review, correct, explicitly verify | Finalization without required validation |
| `in_review` | A human review is active | Read, correct, verify, complete review | Finalization unless completion requirements pass |
| `reviewed` | Required review work is complete but not necessarily finalized | Read, controlled correction with re-review, finalize if valid | Treating status as prediction eligibility |
| `finalized` | Immutable approved snapshot | Read and history retrieval | Corrections, verification changes, status mutation |

### Recommended transitions

| From | To | Allowed actor | Required conditions |
|---|---|---|---|
| `draft` | `in_review` | Owner clinician; administrator only if explicitly approved | Active report and authorized record |
| `in_review` | `reviewed` | Owner clinician; administrator only if explicitly approved | Required review fields addressed; unresolved issues explicitly handled |
| `reviewed` | `finalized` | Owner clinician; administrator only if explicitly approved | Completeness and integrity checks pass; explicit finalization action |
| `reviewed` | `in_review` | Authorized clinician | Further review required |
| `in_review` | `draft` | Authorized clinician under an explicit reset policy | Reset reason required |
| `finalized` | any mutable state | Nobody | Not permitted; amendments are out of scope |

Every transition should be validated in a locked transaction and audited with actor, record ID, previous status and new status. It must not include clinical values, OCR text or correction reasons in audit metadata.

### Correction after review

A correction to a `reviewed` record should move the record back to `in_review` or `draft`, depending on the approved policy. The safest default is `in_review`, because the record remains a deliberate review artifact while requiring re-review before finalization.

The correction event must remain append-only. The status transition and correction must be atomic.

## 4. Field-level verification policy

The current statuses that can be observed are primarily `unverified` and `missing`. There is no verified status contract in the model or migration.

Recommended application vocabulary:

- `unverified`: no human verification has been recorded.
- `verified_original`: a human checked the extracted value and accepted it unchanged.
- `corrected`: a human supplied a reviewed value.
- `missing`: the source did not provide a usable value.
- `invalid_or_unresolved`: the value exists but cannot be safely accepted without further action.

These names require project-owner approval before implementation. They should not be introduced implicitly by a route.

Explicit verification of an unchanged value is different from correction. It should:

- Preserve original, canonical and reviewed values.
- Set an approved verification status.
- Record the verifying user and timestamp.
- Create a lifecycle/audit event containing identifiers and status only.

Missing values must remain missing. Verification must not fabricate values or mark missing data as clinically acceptable.

## 5. Clinical review versus ML eligibility

Finalization and benchmark prediction eligibility must remain separate.

Recommended independent concepts:

1. Clinical record integrity
   - Record structure is valid.
   - Provenance is preserved.
   - No unresolved persistence errors exist.

2. Human review completeness
   - Required fields have an approved verification state.
   - Missing or unresolved fields are explicitly represented.

3. Benchmark feature eligibility
   - The exact eight model features are available.
   - Units are verified and normalized according to the existing model contract.
   - No required feature is fabricated.

4. Benchmark prediction status
   - A separate prediction operation validates eligibility before invoking the saved model.

A record may be finalized as an accurate representation of an incomplete report while remaining ineligible for benchmark prediction. Missing HbA1c, BMI or another model feature must not be imputed merely to enable finalization.

The model remains a dataset-label benchmark classifier, not a clinically validated maternal-health complication predictor.

## 6. Authorization and accountability

Current effective policy is based on `get_report()`:

| Operation | Clinician owner | Administrator | Reviewer | Unauthenticated |
|---|---:|---:|---:|---:|
| View active record | Yes | Yes | No under current report policy | 401 |
| Correct value | Yes | Yes | 403 | 401 |
| View correction history | Yes | Yes | No under current report policy | 401 |
| Start review | Recommended: yes | Requires explicit approval | Requires explicit approval | 401 |
| Verify value | Recommended: yes | Requires explicit approval | Requires explicit approval | 401 |
| Complete review | Recommended: yes | Requires explicit approval | Requires explicit approval | 401 |
| Finalize record | Recommended: owner clinician | Do not assume automatically | No by default | 401 |
| View finalized record/history | Yes if report active | Yes | No under current policy | 401 |

Administrative access should not automatically equal clinical sign-off. The project owner must decide whether administrators are permitted to finalize clinical records or only manage access and system operations.

Unrelated clinicians should receive safe `404` responses to preserve ownership isolation. Archived reports should remain inaccessible through normal record, correction and history routes.

## 7. Database and migration assessment

### Essential gaps

The existing schema is insufficient for durable lifecycle accountability without at least application conventions and preferably a migration:

- No status check constraint or enum.
- No finalized-by identity or finalized timestamp.
- `reviewed_by_user_id` and `reviewed_at` do not distinguish review completion from finalization.
- No field-verification actor or timestamp.
- No lifecycle transition/event table.
- No `updated_at` or optimistic concurrency token.

### Recommended migration

Before production finalization, add:

- A constrained status vocabulary, preferably enforced at the database level.
- `finalized_by_user_id` and `finalized_at` on `clinical_records`.
- A field verification history table, or equivalent actor/timestamp fields if only the latest verification is required.
- A lifecycle event table containing record ID, actor, prior status, new status, action, reason category if approved, and timestamp.
- `updated_at` or an integer revision for optimistic concurrency.

Do not add these changes until the status vocabulary and administrator-signoff policy are approved.

### Optional future enhancements

- Amendment lineage through `supersedes_record_id`.
- Idempotency keys for lifecycle requests.
- Database triggers for finalized immutability.
- Separate clinical reviewer identity from administrative actor identity.

## 8. Proposed API contracts

These endpoints are proposed; they are not implemented in this phase.

### Start review

`POST /api/clinical-records/{record_id}/review/start`

Request: optional empty object or approved review context.

Response: record ID, previous status, new status, actor-safe metadata and timestamp.

Rules:

- Active authorized report only.
- `draft → in_review` only.
- Lock the record with PostgreSQL `FOR UPDATE`.
- Return `409` for invalid transition or concurrent state conflict.
- Audit the transition atomically.

### Verify a value

`POST /api/clinical-records/{record_id}/values/{value_id}/verify`

Request:

```json
{
  "verification_status": "verified_original"
}
```

The status value requires approval. The endpoint must verify that the value belongs to the record, preserve all value representations, record actor/timestamp and audit the operation.

### Complete review

`POST /api/clinical-records/{record_id}/review/complete`

Request: explicit completion confirmation, for example `{ "confirm": true }`.

Rules:

- `in_review → reviewed`.
- Validate that all required review decisions are represented.
- Do not require every field to have a non-missing value.
- Reject unresolved invalid fields unless the approved policy permits explicit unresolved outcomes.

### Finalize

`POST /api/clinical-records/{record_id}/finalize`

Request: explicit confirmation and optionally a client revision token after a concurrency field is added.

Rules:

- `reviewed → finalized` only.
- Require explicit authorization and all required integrity checks.
- Store finalized actor and timestamp.
- Make later corrections and status changes fail with `409`.
- Audit atomically.

### Lifecycle metadata

`GET /api/clinical-records/{record_id}/lifecycle`

Return current status, review/finalization timestamps and authorized lifecycle history. Do not return OCR text, storage data or unnecessary internal identifiers.

## 9. Transaction and concurrency strategy

Every lifecycle mutation should:

1. Resolve the record and associated report.
2. Apply existing ownership and archive authorization.
3. Lock the clinical record row with PostgreSQL `FOR UPDATE`.
4. Re-read status and relevant values after the lock.
5. Validate the transition against the locked state.
6. Apply status/attribution changes and lifecycle events.
7. Flush the record and audit event together.
8. Leave commit/rollback to the request boundary.

Specific races:

- Concurrent corrections: existing record locking serializes them, but there is no optimistic stale-client detection.
- Verification versus correction: both must lock the same record and value, then re-read state.
- Completion versus correction: the lock determines ordering; a correction after completion should invalidate or reject completion according to the approved policy.
- Correction versus finalization: finalization must lock and re-check status; it must never finalize a stale snapshot.
- Duplicate finalization: return `409` after the first request commits.
- Archive versus finalization: report/archive and lifecycle operations need a consistent lock order to avoid races. The safest approach is to lock the report and clinical record in a documented order.
- Request replay: row locking does not provide idempotency. Replayed requests may create duplicate lifecycle events unless an idempotency mechanism is added later.

Process-local Python locks must not be used as the integrity mechanism.

## 10. Acceptance-test matrix

| Area | Required tests |
|---|---|
| Transitions | Valid draft→in_review→reviewed→finalized; invalid skips and reversals |
| Verification | Accept unchanged verified value; reject unsupported status; preserve all provenance |
| Corrections | Correction after reviewed requires re-review; finalized correction rejected |
| Missing data | Missing values remain explicit; no fabricated model features |
| ML separation | Finalized incomplete record remains prediction-ineligible |
| Authorization | Owner clinician, administrator policy, reviewer denial, cross-owner 404, unauthenticated 401 |
| Archive | Archived records reject lifecycle mutations and normal history access |
| Immutability | Finalized values, status and provenance cannot be changed |
| Concurrency | Concurrent correction/finalization produces one serialized valid outcome |
| Duplicate requests | Duplicate finalization and repeated lifecycle requests return safe conflicts |
| Stale clients | Revision/token mismatch returns `409` after concurrency support exists |
| Transactions | Failed transition rolls back record, lifecycle event and audit event together |
| Privacy | Audit metadata contains identifiers/status only; APIs exclude OCR text and storage paths |
| PostgreSQL | Live tests use independent sessions and assert PostgreSQL backend |

## 11. Recommended implementation sequence

### 5D-4D-1 — Contract decisions

- Approve status and verification vocabularies.
- Decide whether administrators may finalize.
- Define treatment of unresolved and missing fields.
- Define whether correction from `reviewed` returns to `in_review`.

### 5D-4D-2 — Persistence foundation

- Add approved schema fields/tables through a reviewed migration.
- Add lifecycle event and verification persistence.
- Add status constraints and concurrency metadata where approved.

### 5D-4D-3 — Lifecycle service

- Implement locked transition service.
- Implement explicit field verification.
- Keep commit/rollback at the caller boundary.
- Add atomic audit events.

### 5D-4D-4 — APIs and schemas

- Add transition, verification, finalization and lifecycle-history routes.
- Reuse report authorization.
- Add safe response schemas and error mappings.

### 5D-4D-5 — Verification

- Run SQLite unit tests.
- Run live PostgreSQL transition, rollback, concurrency and cleanup tests.
- Verify benchmark eligibility remains separate from finalization.

## 12. Decisions requiring project-owner approval

1. Exact lifecycle status values and allowed transitions.
2. Exact `verification_status` values.
3. Whether administrators may perform clinical finalization.
4. Whether reviewers may verify, complete or finalize, given the current effective reviewer denial policy.
5. Whether a missing field can be explicitly verified as missing.
6. Whether a correction to `reviewed` returns to `in_review` or `draft`.
7. Whether finalization requires all extracted fields to be verified, or only all required fields to have an explicit disposition.
8. Whether lifecycle history must expose actor identifiers to authorized clients.
9. Whether amendment lineage is required after finalization; amendments are out of scope here.

## 13. Risks and limitations

- Free-form status strings permit unsupported values unless application and database constraints are added.
- Existing reviewed-by fields are not sufficient to distinguish review completion from finalization.
- Existing correction locking prevents many lost updates but does not provide optimistic stale-client detection or idempotency.
- Current extraction has a haemoglobin rule but no verified HbA1c rule; these must not be conflated.
- `processing_service.py` provides technical validation, not clinical normality or diagnostic validation.
- Finalization must not imply benchmark model eligibility.
- Reviewer role permissions in the catalog include review-related permissions, while the effective report policy currently denies reviewer report access. This policy mismatch requires an explicit decision before lifecycle implementation.

## 14. Recommendation

Phase 5D-4D should not begin with routes. First approve the lifecycle and verification contracts, then implement the persistence migration and locked service layer. The existing clinical-record, correction, audit and report-authorization services are reusable, but finalization accountability and field verification cannot be represented completely by the current schema alone.

No clinical validity or diagnostic claim is made by this assessment.
