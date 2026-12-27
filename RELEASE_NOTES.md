# MaternalAI — Season 1: Foundation

**Version:** v0.1.0-season1

**Release date:** 2026-12-28

**Status:** Academic functional prototype / pre-release

Season 1 consolidates authentication and roles, PostgreSQL persistence, patient/report management, OCR, extraction and normalization, human clinical review and correction history, finalization, experimental benchmark classification, prediction history and SHAP explanations.

The model classifies existing Low/Mid/High labels from Mathernal_Risk.csv. It is not a clinically validated diagnosis or prediction of pregnancy complications. Its probability values are model outputs. SHAP explains model behavior, not clinical causation.

## Model and data

The approved Random Forest is identified by the SHA256 in backend/models/maternal-risk-v1/model_artifact_manifest.json. The 11.8 MB binary is intentionally excluded from Git; an authorized local artifact must be placed at the documented path. Raw source data, row-level split assignments and individual SHAP explanations are excluded for privacy. Aggregate evaluation and global SHAP artifacts are included.

## Verification scope

A manual synthetic browser walkthrough was recorded. Backend and frontend automated suites are available in the repository. Live PostgreSQL integration requires a disposable PostgreSQL database; a successful database check is reported only when actually run in that environment. Full automated browser regression has not been completed.

## Known limitations

- Experimental dataset-label benchmark only; no independent clinical validation.
- Dataset label-generation criteria are not fully documented.
- Stale revision handling and SHAP class-basis/aggregation labeling need follow-up.
- Browser correction and incomplete-report scenarios need broader automated coverage.
- Landing page, mobile responsiveness, accessibility and final demonstration polish remain open.

See README.md, docs/season1-artifact-inventory.md and docs/season2-backlog.md.
