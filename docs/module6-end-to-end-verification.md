# MaternalAI End-to-End Verification Report

**Run type:** Manual browser walkthrough using synthetic data  
**Date observed:** December 27, 2026  
**Environment:** Local MaternalAI web application (`127.0.0.1:5189`); the UI identified the persisted clinical workflow as PostgreSQL records  
**Purpose:** Demonstrate the persisted report-to-benchmark workflow. This is not a clinical validation study.

## Executive summary

A synthetic antenatal PDF was uploaded to a synthetic patient, processed through OCR, persisted as a clinical record, reviewed, finalized, and submitted to the experimental benchmark model. The interface saved the result and displayed a High Risk dataset-label classification with model probabilities and eight SHAP contribution values.

The workflow completed successfully after refreshing the record and verifying the final source-backed field. No values were manually changed or inferred. No automated test suite or independent database inspection was performed as part of this browser walkthrough.

## Workflow evidence

| Step | Observed result |
|---|---|
| Synthetic patient | Created and selected patient reference `SYNTH-WALK-20261227-01` |
| Report upload | `MaternalAI-synthetic-complete-test-report.pdf`, PDF, approximately 6.2 KB; upload succeeded |
| OCR | Attempt 1 completed; 502 characters reported |
| Clinical record | Version 1 persisted, initially draft; 13 extracted values displayed with source text |
| Human review | Source-backed values were verified in the UI. BMI showed `24.5 kg/m²`; HbA1c showed `5.9%` |
| Review completion | Completed; lifecycle event shown as `complete_review`; revision 16 |
| Finalization | Finalized; lifecycle event shown as `finalize`; revision 17 |
| Prediction | Eligible benchmark classification generated and saved |

The displayed fields included age, gestational age, blood pressure, pulse, temperature, haemoglobin, fasting blood glucose, urine protein, urine glucose, weight, BMI, HbA1c, and a synthetic patient identifier. The model result used its eight canonical model features; haemoglobin and other non-model fields were not presented as model inputs.

## Benchmark result shown by the application

**Predicted dataset label:** High Risk

| Model output category | Probability shown |
|---|---:|
| Low Risk | 38.3% |
| Mid Risk | 18.7% |
| High Risk | 43.0% |

The values sum to 100.0%. They are model outputs for reproducing the existing dataset categories, not probabilities of a maternal complication.

### SHAP values shown

The application displayed these eight signed contribution values:

| Canonical feature | Displayed value |
|---|---:|
| age | -0.0152 |
| temperature | 0.0791 |
| pulse | -0.0892 |
| systolic_blood_pressure | -0.0460 |
| diastolic_blood_pressure | 0.2113 |
| bmi | -0.0026 |
| hba1c | -0.0191 |
| fasting_blood_glucose | -0.0190 |

The result view stated that SHAP explains the benchmark model's behavior, not medical causation. The visible screen did not identify the class basis/aggregation convention for the displayed contribution list, so this report records the values as rendered and does not interpret their clinical meaning.

## Issue observed and resolution

The first attempt to complete review returned a stale-record/revision message. The record had 12 verified fields while the synthetic patient identifier remained unverified. After verifying that source-matched identifier, the record reached revision 15; completing review then succeeded at revision 16. Finalization succeeded at revision 17. No source values were edited to resolve this issue.

## Scope and limitations

- All report and patient content used in this walkthrough was synthetic.
- This was a manual browser demonstration, not an automated regression run.
- The UI labeled the persisted workflow as PostgreSQL records, but this walkthrough did not independently connect to PostgreSQL to verify rows or migrations.
- No independent model-artifact inspection, SHAP additivity check, or model validation was performed during this walkthrough.
- The classification is an experimental dataset-label benchmark only. It is not a diagnosis, clinical risk prediction, or medical recommendation.
- SHAP values describe model behavior and are not causal clinical factors.

## Conclusion

The visible end-to-end workflow completed from synthetic report upload through persisted OCR, clinical review, finalization, benchmark prediction, and displayed SHAP values. The only observed interruption was the stale review-completion attempt, resolved by refreshing the record state through the workflow and verifying the remaining source-backed field.
