# MaternalAI Module 6 Phase 5 Frontend Integration Assessment

Status: read-only assessment

This document describes the current frontend and backend integration boundary. It does not change application behavior or claim that frontend integration has been implemented.

## 1. Existing frontend architecture

The frontend is a small React 19/Vite application:

- Entry point: `frontend/src/main.jsx`
- Primary UI: `frontend/src/App.jsx`
- Global styles: `frontend/src/index.css`
- Application styles: `frontend/src/App.css`
- Build tooling: Vite with `@vitejs/plugin-react`
- Runtime dependencies: React and React DOM only

There are currently no separate components, hooks, API clients, routing libraries, state-management libraries, authentication modules or test framework configured in `frontend/package.json`.

`App.jsx` contains the landing page and the complete workspace in one component. It defines a local `Icon` component, file-size formatting, upload handling, OCR, extraction, processing, editing, verification and display logic.

The visual conventions are already coherent and should be preserved:

- Warm cream, rose, lilac and plum palette.
- Rounded cards and pill-shaped actions.
- A sidebar workspace layout on larger screens.
- Responsive CSS media queries in `App.css`.
- Human-review language and non-diagnostic safety messaging.
- Synthetic/de-identified report messaging.

## 2. Current frontend workflow

The current workflow is entirely component-state driven:

1. The landing view changes to the workspace through `view` state.
2. A user selects or drags a PDF, PNG, JPG or JPEG file into the browser.
3. The client checks the filename extension, empty-file condition and 15 MB size limit.
4. The file is sent to `POST /api/ocr`.
5. OCR response data is held in `result` state, including extracted text.
6. `POST /api/extraction` receives only the extracted text.
7. Extracted fields are held in `fields` state.
8. The user edits field values locally and toggles a local `verification_status`.
9. `POST /api/processing` receives the edited field list.
10. Validation output is held in `processingResult` state.
11. OCR text can be copied through the browser clipboard.

The current frontend does not call:

- Authentication endpoints.
- Patient endpoints.
- Medical report endpoints.
- Benchmark prediction.
- SHAP explanation.

It does not persist the selected report, OCR result, extracted values, corrections or processing result to PostgreSQL. Refreshing the page loses all workflow state. The selected file itself remains only in the browser file input until cleared or the page is left.

The current `verified` button is a UI flag only. It is not sent to a persistence endpoint and does not itself authorize benchmark inference. The backend processing endpoint currently validates the submitted field values but does not provide a persisted clinical-record workflow.

## 3. Actual backend API contracts

The frontend integration should use the following actual request and response shapes.

### Authentication

#### `POST /api/auth/register`

Request:

```json
{
  "email": "user@example.test",
  "password": "at-least-12-characters",
  "display_name": "Optional display name"
}
```

Response `201`:

```json
{
  "id": "uuid",
  "email": "user@example.test",
  "display_name": "Optional display name",
  "is_active": true,
  "roles": ["reviewer"]
}
```

Public registration always receives the reviewer role. The frontend must not present public role selection as a way to obtain clinician or administrator privileges.

#### `POST /api/auth/login`

Request:

```json
{
  "email": "user@example.test",
  "password": "..."
}
```

Response `200`:

```json
{
  "access_token": "...",
  "refresh_token": "...",
  "token_type": "bearer",
  "expires_in": 900
}
```

Invalid credentials return a generic `401`. Rate limiting may return `429`.

#### `POST /api/auth/refresh`

Request:

```json
{
  "refresh_token": "..."
}
```

Response has the same `TokenResponse` shape. Refresh tokens rotate and a reused/revoked token returns `401`.

#### `POST /api/auth/logout`

Request:

```json
{
  "refresh_token": "..."
}
```

Response: `204 No Content`.

#### `GET /api/auth/me`

Requires `Authorization: Bearer <access_token>`.

Response is the `UserResponse` shape above. Disabled accounts are rejected by the backend even if an access token has not yet expired.

### Patients

All patient endpoints require a bearer access token.

#### `POST /api/patients`

Clinicians create patients owned by themselves. Administrators may create patients. Reviewers receive `403`.

Request:

```json
{
  "patient_reference": "PATIENT-REFERENCE",
  "display_name": "Optional display name"
}
```

Response `201`:

```json
{
  "id": "uuid",
  "patient_reference": "PATIENT-REFERENCE",
  "display_name": "Optional display name",
  "is_active": true,
  "created_at": "timestamp",
  "updated_at": "timestamp"
}
```

#### `GET /api/patients`

Query parameters:

- `limit`: integer from 1 to 100, default 50
- `offset`: non-negative integer, default 0
- `search`: optional patient-reference search string

Response:

```json
{
  "patients": [/* PatientResponse */],
  "total": 0,
  "limit": 50,
  "offset": 0
}
```

Clinicians see their own active patients. Administrators see all active patients. Reviewers are not granted patient-management access by the current patient route policy.

#### `GET /api/patients/{patient_id}`

Returns `PatientResponse`. Unrelated clinicians receive `404` rather than disclosure of another owner's patient.

#### `PATCH /api/patients/{patient_id}`

Request fields are optional but restricted to:

```json
{
  "patient_reference": "Updated reference",
  "display_name": "Updated display name"
}
```

Ownership cannot be changed through this endpoint.

#### `DELETE /api/patients/{patient_id}`

This is an archive/deactivation operation. It returns the `PatientResponse` with `is_active: false`; it is not permanent deletion.

### Medical reports

All report endpoints require a bearer access token.

#### `POST /api/patients/{patient_id}/reports`

Multipart form upload with field name `file`.

Clinicians may upload only to their own active patients. Administrators may upload to any active patient. Reviewers are denied.

Response `201`:

```json
{
  "id": "uuid",
  "patient_id": "uuid",
  "original_filename": "report.pdf",
  "media_type": "application/pdf",
  "sha256": "hex checksum",
  "size_bytes": 12345,
  "page_count": 1,
  "status": "uploaded",
  "deleted_at": null,
  "created_at": "timestamp",
  "updated_at": "timestamp"
}
```

The response intentionally excludes `storage_key` and filesystem paths. Duplicate active uploads return `409`; invalid files return `400`; oversized files return `413`.

#### `GET /api/patients/{patient_id}/reports`

Query parameters:

- `limit`: integer from 1 to 100, default 50
- `offset`: non-negative integer, default 0
- `include_archived`: boolean, default false

Response:

```json
{
  "reports": [/* ReportResponse */],
  "total": 0,
  "limit": 50,
  "offset": 0,
  "include_archived": false
}
```

Normal listing excludes archived reports. Authorized users may explicitly request archived metadata with `include_archived=true`.

#### `GET /api/reports/{report_id}`

Returns safe `ReportResponse` metadata. Archived reports return safe `404` for direct retrieval.

#### `GET /api/reports/{report_id}/download`

Returns a streamed file after authorization. The backend supplies a sanitized `Content-Disposition` header and validated media type. Archived reports return safe `404`. The frontend should treat the response as a binary download, not JSON.

#### `DELETE /api/reports/{report_id}`

Soft-archives the report and returns `ReportResponse` with archived status. The physical file remains in private storage.

### Existing OCR, extraction and processing endpoints

#### `POST /api/ocr`

Unauthenticated legacy/in-memory OCR endpoint. Multipart field: `file`.

Response:

```json
{
  "success": true,
  "filename": "report.pdf",
  "page_count": 1,
  "character_count": 123,
  "extracted_text": "..."
}
```

This endpoint does not create a `MedicalReport` database record and should remain unchanged during the first frontend integration steps.

#### `POST /api/extraction`

Request:

```json
{
  "extracted_text": "..."
}
```

Response contains `success`, `fields`, `field_count` and `missing_fields`. Each field includes its key, label, value, original value, unit, source text, confidence and verification status.

#### `POST /api/processing`

Request:

```json
{
  "fields": [/* ExtractedField[] */],
  "record_id": null
}
```

Response contains processed fields and a summary with missing count, completeness, duplicate keys, inconsistent values and incomplete status.

#### `POST /api/benchmark/predict`

Request must contain exactly the eight canonical features and explicit units:

```json
{
  "features": {
    "age": 28,
    "temperature": 37.0,
    "pulse": 78,
    "systolic_blood_pressure": 112,
    "diastolic_blood_pressure": 74,
    "bmi": 24.5,
    "hba1c": 5.4,
    "fasting_blood_glucose": 92
  },
  "units": {
    "age": "years",
    "temperature": "°C",
    "pulse": "beats/min",
    "systolic_blood_pressure": "mmHg",
    "diastolic_blood_pressure": "mmHg",
    "bmi": "kg/m²",
    "hba1c": "%",
    "fasting_blood_glucose": "mg/dL"
  }
}
```

The response contains `prediction`, `model_probabilities`, `validation_status` and a non-clinical-use disclaimer. The current endpoint is not authenticated, and it must not be presented as a clinical diagnosis.

#### `POST /api/benchmark/explain`

Uses the same request as prediction and returns prediction data plus `feature_order`, `base_values`, `shap_values` and `contributions_for_prediction`. SHAP values explain the benchmark model output, not causal clinical factors.

## 4. Integration requirements

### API base URL

The current frontend uses:

```js
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'
```

This is a useful convention to retain. Add a frontend `.env.example` later with a non-secret API URL, for example:

```env
VITE_API_BASE_URL=http://localhost:8000
```

No JWT secret, database URL or private storage path belongs in frontend environment variables.

### Authentication storage and refresh

The current app has no token handling. The safest initial design is an in-memory auth context for the access token and refresh token, with a deliberate decision about refresh-token persistence before implementation:

- Avoid `localStorage` for refresh tokens because any XSS can read them.
- Prefer an httpOnly, secure, same-site cookie design if the backend is later adapted to support it.
- If the existing JSON refresh-token contract must be used initially, keep the refresh token in memory for development and accept that a page reload requires login.
- Do not put tokens in URLs or log them.
- Store the access token only in an in-memory client module/context.

The frontend API client should retry an expired access token once using `/api/auth/refresh`, update the in-memory token pair, then retry the original request. A failed refresh must clear auth state and redirect/show the login screen. Concurrent refreshes should be serialized so several failed requests do not rotate the same refresh token simultaneously.

### Role-aware UI

Use the `roles` array returned by `/api/auth/me` as a display hint only. The backend remains authoritative.

- Administrator: all authorized patient/report views, cross-owner administration and future user-management UI.
- Clinician: own patient management, own report upload/list/detail/download/archive.
- Reviewer: current backend report routes deny reviewer access; do not show report-management actions unless backend assignment permissions are added later.

The UI should handle `401` as an authentication/session problem and `403` as an authenticated permission denial. A `404` on another owner's patient/report should not be converted into a disclosure such as “the record exists but is restricted.”

### Patient and report state

The frontend should introduce a small API/service layer before adding broad state management. Recommended responsibilities:

- `authApi`: register, login, refresh, logout and current user.
- `patientsApi`: list, create, detail, update and archive.
- `reportsApi`: upload, list, metadata, download and archive.
- `clinicalApi`: preserve the current OCR, extraction and processing calls.
- `benchmarkApi`: predict and explain, with explicit feature/unit validation.

The current review state should be retained as a draft working state, but it should gain explicit lineage fields:

- Original OCR response.
- Extracted field values and source text.
- Human-reviewed values.
- Canonical processed values.
- Validation result.
- Associated persisted report ID.

No prediction should be sent until all required canonical model fields and verified units pass the backend validation contract.

### Upload and download behavior

The existing browser-side extension and 15 MB checks are useful for early feedback but are not security controls. The backend remains authoritative.

For persisted upload:

1. Authenticate the user.
2. Load/select an authorized patient.
3. Send `FormData` with exactly the `file` field to the report upload endpoint.
4. Store the returned safe report metadata and report ID.
5. Use the report download endpoint for authorized downloads.
6. Treat downloads as blobs and use a temporary object URL or browser navigation; never construct a filesystem URL.

The frontend must not display or store `storage_key` because it is not part of the public schema.

### Error and loading states

Each network operation should have independent loading and error state. The existing component has separate OCR, extraction and processing flags; this pattern can be generalized into request-state helpers.

The client should handle:

- `400`: validation or unsupported file/input error.
- `401`: clear or refresh session, then redirect to login if refresh fails.
- `403`: show permission denial without retrying.
- `404`: show unavailable/not-found state without exposing ownership details.
- `409`: duplicate patient/report conflict.
- `413`: upload too large.
- `429`: login throttling message.
- `503`: service/storage/model unavailable.
- Network failure: backend unavailable message without exposing credentials or internal paths.

Do not display raw backend exception traces or internal storage details.

### CORS and development configuration

The backend currently allows:

- `http://localhost:5173`
- `http://127.0.0.1:5173`
- `FRONTEND_ORIGIN` or the localhost default

The Vite configuration has no proxy. Development can therefore use `VITE_API_BASE_URL=http://localhost:8000` with the backend CORS configuration. However, `main.py` currently sets `allow_methods=["GET", "POST"]`, while the patient/report workflow requires `PATCH` and `DELETE`. Before frontend CRUD integration, backend CORS must permit the required methods, or Vite development proxying must be deliberately introduced. This is a backend/configuration integration issue to resolve before enabling patient updates and archival from the browser.

The backend currently uses `allow_credentials=False`. Bearer tokens in the `Authorization` header do not require credentialed CORS requests. If the design later moves refresh tokens to cookies, CORS and `allow_credentials` must be reconsidered together.

## 5. Missing frontend functionality

The current frontend lacks:

- Login and logout screens.
- Session restoration and refresh handling.
- Current-user and role display.
- Patient selection and patient management screens.
- Persisted report upload associated with a patient.
- Report list, detail, download and archive controls.
- Separation between legacy in-memory OCR and persisted report workflow.
- Report history and archived-report display.
- API error normalization.
- Centralized loading/cancellation handling.
- Frontend tests.

The current UI also labels the workspace as Module 3 and says uploads are “in memory only.” Those labels should remain until persisted-report integration is actually implemented, then be updated deliberately rather than prematurely.

## 6. Proposed frontend architecture

Preserve React, Vite, the current CSS and the existing screen design. Add small modules rather than replacing the application.

Suggested structure:

```text
frontend/src/
  api/
    client.js
    authApi.js
    patientsApi.js
    reportsApi.js
    clinicalApi.js
    benchmarkApi.js
  auth/
    AuthContext.jsx
    ProtectedRoute.jsx
    rolePolicy.js
  components/
    LoadingState.jsx
    ErrorState.jsx
    PatientSelector.jsx
    PatientList.jsx
    ReportList.jsx
    ReportUpload.jsx
    ReportMetadata.jsx
    ClinicalReviewPanel.jsx
    BenchmarkResult.jsx
    ShapExplanation.jsx
  pages/
    LoginPage.jsx
    WorkspacePage.jsx
    PatientsPage.jsx
    PatientReportsPage.jsx
  App.jsx
```

This is a suggested direction, not a requirement to create all files at once. The first increment should add only the API client and authentication boundary.

## 7. Incremental implementation plan

### Phase 5A — API client and authentication foundation

Create:

- `frontend/src/api/client.js`
- `frontend/src/api/authApi.js`
- `frontend/src/auth/AuthContext.jsx`
- A minimal login component or login view

Modify:

- `frontend/src/App.jsx`
- Possibly `frontend/src/index.css` or `App.css` for matching login states

Implement:

- API base URL usage.
- Bearer access-token injection.
- Login, current-user, logout and refresh behavior.
- Safe 401 handling.
- Role-aware session context.

Verify registration is not presented as privileged role selection.

### Phase 5B — Patient workspace

Create:

- `patientsApi.js`
- Patient list/detail/form components

Modify:

- `App.jsx` and workspace navigation

Implement:

- Authenticated patient list with limit/offset/search.
- Clinician-owned patient views.
- Administrator cross-owner views.
- Patient creation, edit and archive where the role allows it.
- Safe 403/404 handling.

Before browser testing PATCH/DELETE, resolve the backend CORS method configuration or use an explicit Vite proxy.

### Phase 5C — Persisted report workflow

Create:

- `reportsApi.js`
- Report upload/list/detail/download components

Modify:

- Existing upload area in `App.jsx`, preserving its styling and drag/drop behavior.

Implement:

- Patient selection before upload.
- Authenticated multipart upload.
- Report metadata/history.
- Secure blob download.
- Soft archive.
- Clear distinction between “persisted report” and legacy `/api/ocr` in-memory mode.

Do not remove the working `/api/ocr` flow until the persisted workflow is verified end to end.

### Phase 5D — Clinical review lineage

Create or extract:

- `clinicalApi.js`
- Reusable clinical review components

Modify:

- Existing review state in `App.jsx` by extracting it into smaller components/hooks.

Implement:

- Load OCR or report-related work context.
- Preserve original extracted values separately from edits.
- Preserve source text and units.
- Display validation status and warnings.
- Prevent incomplete or invalid canonical values from proceeding to benchmark inference.

This phase should not invent persistence endpoints that do not currently exist. The existing backend does not expose OCR-result or clinical-record CRUD routes, so the frontend must not claim that the review has been saved to PostgreSQL until such routes exist.

### Phase 5E — Benchmark and SHAP presentation

Create:

- `benchmarkApi.js`
- Benchmark result and SHAP presentation components

Modify:

- Clinical review completion flow and workspace navigation.

Implement:

- Exact eight-feature mapping in backend order.
- Explicit canonical units.
- Client-side completeness checks for usability, with backend validation remaining authoritative.
- Non-clinical benchmark disclaimer.
- Class probabilities and prediction display.
- SHAP contribution display with clear non-causal language.

The current inference and SHAP endpoints are not authenticated and do not persist predictions. That limitation must be surfaced in the UI and addressed in a later backend phase if patient-linked prediction history is required.

## 8. Risks and dependencies

1. **CORS method mismatch:** current backend CORS allows only GET and POST, but patient/report update and archive operations require PATCH and DELETE.
2. **No frontend auth yet:** all persisted APIs require bearer tokens.
3. **Refresh token exposure:** JSON refresh tokens require a deliberate browser storage policy.
4. **Legacy versus persisted workflow:** `/api/ocr` is in-memory and unauthenticated, while report APIs are authenticated and persisted.
5. **No clinical persistence routes:** OCR results, clinical records and correction events exist in the database model but do not currently have frontend-facing CRUD endpoints.
6. **Inference/SHAP are not authenticated:** the UI must not imply that results are patient-authorized or persisted.
7. **Role policy mismatch:** current report routes explicitly allow administrator/clinician ownership behavior, while reviewer access is denied. The frontend should follow observed backend responses rather than infer future reviewer assignment capabilities.
8. **Single-component complexity:** extracting components too aggressively could disrupt the approved workflow; extraction should be incremental with regression tests after each step.
9. **Large report lists:** the report endpoint currently materializes a patient’s report list before slicing pagination in the route. The frontend should still use pagination, but large-scale optimization remains a backend concern.

## 9. Test strategy

Add frontend tests incrementally rather than introducing a large framework change immediately.

At minimum, test:

- API client base URL and bearer header behavior.
- Login success, generic failure, refresh rotation and logout.
- Expired access-token recovery and refresh failure logout.
- Role-based visibility for administrator, clinician and reviewer.
- Patient list pagination and search.
- Patient ownership error handling.
- Multipart report upload and 400/409/413 responses.
- Metadata exclusion of storage keys.
- Download as a blob with safe filename handling.
- Archive state and archived-list behavior.
- Existing OCR/extraction/processing flow remains functional.
- Missing clinical features prevent benchmark requests.
- Benchmark and SHAP disclaimers are always visible.

Use mocked API responses for deterministic component tests and keep the live PostgreSQL workflow as a separate integration test. Do not place real credentials or patient information in frontend fixtures.

## 10. Safest first implementation step

The safest first step is **Phase 5A: introduce a small API client and an in-memory authentication context with a login screen**, without changing the existing OCR/review workflow.

After authentication is verified, add patient selection and report persistence in Phase 5B/5C. This keeps the existing working clinical review screen available while establishing the authorization boundary required by the new patient and report APIs.

No frontend implementation has been performed as part of this assessment.
