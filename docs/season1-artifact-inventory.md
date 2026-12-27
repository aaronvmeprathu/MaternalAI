# Season 1 portability and artifact inventory

## Consolidated project contents

| Item | Source / prior location | Project destination | Runtime required | Reproducibility role | Privacy/licensing and Git decision |
|---|---|---|---|---|---|
| Approved Random Forest binary | Prior development workspace, module4-baseline/random_forest.joblib | backend/models/maternal-risk-v1/random_forest.joblib | Yes for prediction/SHAP | Exact approved fitted pipeline | 11.8 MB, derived from health data; copied locally and gitignored pending privacy review |
| Feature schema | Approved baseline output | backend/models/maternal-risk-v1/feature_schema.json | Yes beside model | Canonical order, preprocessing and limitations | Aggregate schema; committed |
| Model configuration and training metadata | Approved baseline output | backend/models/maternal-risk-v1/model_config.json and training_metadata.json | No | Model settings, versions and split counts | Aggregate only; committed |
| Evaluation results | Approved baseline output | backend/models/maternal-risk-v1/evaluation_results.json | No | Actual comparison/test metrics and provenance hashes | Aggregate metrics only; pseudonymous profile-group hashes removed; committed |
| Feature importance | Prior reliability audit output | backend/models/maternal-risk-v1/feature_importance.csv | No | Aggregate feature rankings | Aggregate only; committed |
| Global and class-specific SHAP bars | Prior Module 5 output | docs/assets/module5/ | No | Aggregate explanatory visuals | Aggregate plots only; committed |
| Individual SHAP waterfall, beeswarm and JSON | Prior Module 5 output | Not copied | No | Individual explanation examples | May encode sample-level clinical values; excluded |
| Raw Mathernal_Risk.csv | Local Downloads dataset directory; personal path omitted | Not copied | Only for re-audit/retraining | Publisher acquisition instructions and hash in dataset docs | Contains names and identifiers; excluded despite publisher listing CC BY 4.0 |
| Cleaned matrix, exclusion rows and split assignment rows | Prior module4 audit/splits workspace | Not copied | Not needed for runtime | Could support exact training reconstruction with raw source | Patient-linked row references/labels; excluded |
| Split manifest | Prior module4 splits output | Not duplicated | No | Aggregate partition counts are in evaluation metadata | No need to copy |
| Candidate UCI Maternal Health Risk CSV (1,014 rows) | Local Downloads directory | Not copied | No | Distinct candidate, not used for approved model | UCI dataset 863, CC BY 4.0; no local copy redistributed |
| Dataset - Updated.csv | Local Downloads directory | Not copied | No | Exploratory/unknown candidate | Provenance and redistribution terms unverified; excluded |
| Audit, split, training and SHAP scripts | Relevant scripts already in backend/tools | backend/tools/ | For audit/retraining/explanation | Source code preserved | Committed; raw data and patient-level outputs remain external |
| PostgreSQL migration and verification code | Project backend and verification directory | backend/alembic and verification | Migrations and optional synthetic runner | Schema and synthetic workflow checks | Source scripts committed; dumps/evidence ignored |
| Manual E2E verification report | Existing project documentation | docs/module6-end-to-end-verification.md and .pdf | No | Manual walkthrough scope and result | Synthetic workflow; retained |
| Browser screenshots/traces and Playwright results | Project verification/evidence and playwright-results | Not staged | No | Local-only evidence | Excluded; may display report/account details |
| PostgreSQL backup | backend/backups | Not staged | No | Private recovery artifact | Database dump; private and gitignored |
| Python virtual environments, node_modules, build output | Project-local environments | Not copied | No | Recreated from pinned requirements and lockfile | Excluded |
| Tesseract executable and PostgreSQL service | Installed outside project | System installation | Yes for OCR/database | Documented external prerequisites | Do not copy system software |

## Dataset provenance and handling

The approved training source is Mathernal_Risk.csv. Its Mendeley Data record is DOI 10.17632/ckhgtgdg4f.1 (CC BY 4.0); the related article is DOI 10.1186/s12911-026-03343-1. A local source file was previously observed with SHA256 2D5B35AF3C401329CE3DFD8EF0FB48057F66570E7BAE24F6F40C970CB012AE0B and 6,103 rows. It contains Patient ID and Name fields. A reuse license does not establish that publishing identifiable records is appropriate, so the file is excluded.

To reproduce an audit, acquire the dataset from the publisher under current terms, keep it outside Git, verify the hash, and run the existing read-only audit tooling. Derived rows, exclusions and split assignments should also remain local. Do not treat row removal or source labels as clinical validation.

The separate UCI Maternal Health Risk dataset (UCI ID 863) is not the source of the approved model. Dataset - Updated.csv had no verified provenance and was not used.

## Model provenance

- Approved scikit-learn RandomForestClassifier Pipeline; not retrained during consolidation.
- Training environment in metadata: Python 3.13.0, scikit-learn 1.6.1 and joblib 1.4.2.
- Seed 42; train/validation/test counts 4,227 / 906 / 906.
- Feature order: age, temperature, pulse, systolic_blood_pressure, diastolic_blood_pressure, bmi, hba1c, fasting_blood_glucose.
- Units: years, °C, beats/min, mmHg, mmHg, kg/m², %, mg/dL.
- Saved sklearn class order: high risk, low risk, mid risk. API explicitly maps to Low/Mid/High response order.
- Test accuracy and macro F1: 0.9956; High Risk label recall: 1.0; macro one-vs-rest ROC-AUC: 0.9983456556.
- These are metrics against dataset labels, not clinical measures. Validation informed selection; the test partition was held for final evaluation.

The binary is excluded from Git pending model privacy and redistribution assessment. Its complete SHA256 is recorded in the manifest next to the model. Obtain an authorized identical artifact; do not retrain or silently replace it.

## External runtime resources

Python 3.13 and pinned backend packages; Node.js 22.12+ and frontend lockfile; PostgreSQL 16; Tesseract on PATH or TESSERACT_CMD; and the locally supplied model binary.

No runtime path depends on the former Codex workspace. MATERNALAI_MODEL_PATH is an optional override; relative overrides are anchored to backend. The default model path is project-relative. Temporary E2E files are under ignored .local-run.

## Security review performed

Repository history was enumerated for sensitive file types and scanned for common private-key, database-credential URL, JWT/API-secret, bearer-token and previously used test-password patterns. No matches were found outside environment examples. This pattern scan cannot guarantee detection of every secret or personal-data leak. No history rewrite was performed.

Do not stage backend/backups, verification/evidence, verification/playwright-results, model binaries, source data, report storage, local .env files or browser traces. Inspect staged paths before commit.
