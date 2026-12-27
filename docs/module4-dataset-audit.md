# Module 4 Dataset Audit: `Mathernal_Risk.csv`

**Audit date:** 2026-12-22  
**Status:** Read-only audit; no model trained and no source CSV modified  
**Current decision:** **GO for reproducible, non-clinical benchmark training that reproduces the source's existing High/Mid/Low labels. NO-GO for clinical diagnosis, prediction of specific pregnancy complications, or clinical deployment.**

## Target-label contract

MaternalAI Module 4 will perform dataset-based benchmark classification of the
existing `Low`, `Mid`, and `High` labels in `Mathernal_Risk.csv`. These are the
original dataset labels; they are not independently clinically validated.
Accuracy, precision, recall, F1, ROC-AUC, and all other metrics must be
interpreted as benchmark label-reproduction performance only. They must not be
described as clinical accuracy, diagnosis, or prediction of a specific
pregnancy complication.

## 1. Scope and handling

The primary source was the locally authorized `Mathernal_Risk.csv` file obtained from the publisher. The audit read its schema and computed aggregate statistics; it did not publish patient-level rows or identifier values, modify the source CSV, or copy it into the repository. Its observed SHA256 was `2D5B35AF3C401329CE3DFD8EF0FB48057F66570E7BAE24F6F40C970CB012AE0B`.

The file contains columns named `Patient ID` and `Name`. Treat both as potentially identifying data: do not commit or share the raw file. They must not be model features. The public dataset license does not remove privacy, consent, or institutional data-handling obligations.

### Reproducible audit tooling

The read-only audit runner is `backend/tools/audit_maternal_risk.py`. It accepts
the source CSV and an optional output directory. With an output directory it
writes `audit_report.json`, the historical published-rule `exclusions.csv`, the
project-defined `integrity_exclusions.csv`, `all_exclusions.csv`, and a derived
`cleaned_model_matrix.csv`; it never modifies the source file. The derived
matrix excludes `Patient ID` and `Name`.

## 2. Provenance and schema comparison

The Mendeley Data record identifies the file `Mathernal_Risk.csv`, describes more than 6,000 maternal health records from Bangladesh, and lists a CC BY 4.0 license [1]. The associated 2026 data article describes 6,103 initial records from nine facilities in Bangladesh, eight clinical features, two identifier columns, and a three-class `Risk_Level` target [2].

The local file has 6,103 rows and 11 columns. Its schema and observed aggregate ranges are consistent with the article's raw dataset description. Its target counts after applying the article's cleaning rules also exactly match the published cleaned counts. This is strong consistency evidence. The locally audited file hash is recorded above; it identifies that local copy but does not independently prove publisher provenance.

The article describes the cleaned data as 6,058 records. Its Mendeley record lists one CSV and does not provide a separate data dictionary. The paper's feature tables therefore serve as the available variable documentation; those tables contain unit inconsistencies described in section 5.

There are additional source-description discrepancies: the article gives different maternal age limits in different sections (15–45 versus 15–48 years). It also describes 30-minute sensor readings/8-hour monitoring sessions while characterizing the released data as cross-sectional. The CSV has no timestamps or facility field, so repeated-measurement structure and facility-level separation cannot be verified from this file.

### Local schema audit

All columns had zero blank/NA-like values in the local CSV. Numeric fields parsed successfully as numeric; the `Name` and `Status` fields are categorical/text. Types below are inferred from the file values, not declared types in a formal schema.

| Local column | Inferred type | Role | Observed range / values |
|---|---|---|---|
| `Patient ID` | Integer-like | Identifier; exclude | 6,103 distinct IDs |
| `Name` | Text | Potential identifier; exclude | Not inspected or reported |
| `Age` | Integer-like | Feature | 15–250 years |
| `Body Temperature(F) ` | Numeric | Feature | 39.6–104 °F |
| `Heart rate(bpm)` | Integer-like | Feature | 45–150 bpm |
| `Systolic Blood Pressure(mm Hg)` | Integer-like | Feature | 90–169 mmHg |
| `Diastolic Blood Pressure(mm Hg)` | Integer-like | Feature | 9–142 mmHg |
| `BMI(kg/m 2)` | Numeric | Feature | 14.9–27.9 kg/m² |
| `Blood Glucose(HbA1c)` | Integer-like | Feature | 30–50 IFCC mmol/mol; convert to NGSP % |
| `Blood Glucose(Fasting hour-mg/dl)` | Numeric | Feature | 3.5–8.9 mmol/L; convert to mg/dL |
| `Status` | Categorical text | Target | `high risk`, `mid risk`, `low risk` |

### Missing values, duplicates, and class counts

- Missing/blank values: **0** across all 11 columns.
- Exact duplicate rows: **0**.
- Distinct patient IDs: **6,103**.
- Distinct clinical feature profiles: **6,102**; one profile is repeated once. The repeated profile has no conflicting target label.
- Raw target counts: High **2,059 (33.74%)**; Mid **2,043 (33.48%)**; Low **2,001 (32.79%)**.
- Counts after the documented exclusions: High **2,016 (33.28%)**; Mid **2,043 (33.72%)**; Low **1,999 (33.00%)**.
- Counts after the additional project integrity exclusions: High **1,997**; Mid **2,043**; Low **1,999**; total retained **6,039**.

The local CSV has no facility or collection-time column. Its unique IDs do not establish whether independent sites or time periods are represented in a way that can be split for external validation.

## 3. Published cleaning rules: independent count check

The article reports removing 45 implausible samples from the original 6,103 [2]. The stated rules are:

| Published rule | Local audit count |
|---|---:|
| Age greater than 100 years | 1 |
| Body temperature outside 95–105 °F | 43 |
| Diastolic blood pressure below 50 mmHg | 1 |
| Overlap between these rule groups | 0 |
| **Total excluded by the union of rules** | **45** |
| **Rows retained** | **6,058** |

Applying those rules to an in-memory read of the local CSV reproduces the paper's cleaned class counts exactly. The original file was not changed. Any future cleaning must create a separate derived dataset and record each excluded row's reason; it must not silently overwrite or delete the source.

These are the paper's dataset-cleaning rules, not new clinical thresholds for MaternalAI.

### Project-defined integrity exclusions

The audit found 19 additional records where systolic blood pressure was less
than or equal to diastolic blood pressure. These records are excluded under the
separate reason code `INVALID_BP_ORDER`. MaternalAI does not swap, impute, or
silently correct either value. The original 45 published exclusions remain
unchanged and are reported separately. The final derived dataset therefore has
64 total exclusions: 45 published plus 19 project-defined integrity exclusions.

## 4. `Status` label meaning and origin

The source article describes the target as expert-assessed maternal risk categories:

- **High:** described as requiring immediate medical attention/specialist attention.
- **Mid:** described as requiring increased monitoring.
- **Low:** described as standard prenatal care/routine monitoring.

The paper reports expert review/agreement, including a 98.2% agreement figure for a reviewed subset [2]. However, the material reviewed does not provide a reproducible operational rubric specifying exactly how each category was assigned, the clinical criteria or thresholds used, or a complete adjudication procedure. The dataset contains no target such as a confirmed preeclampsia, gestational diabetes, or other complication diagnosis.

Therefore, the defensible learning task is **classification of the dataset's `Status` labels**. It is not a pregnancy-outcome model and must not be described as predicting a specific complication. The paper's reported model accuracy is a result from that publication, not a result of this audit or independent validation of MaternalAI.

## 5. Unit and data-dictionary verification

There is no separate dictionary file in the local folder or in the Mendeley record's file listing. The article's own tables are inconsistent:

### Fasting glucose

- Local header: `Blood Glucose(Fasting hour-mg/dl)`.
- Local values: 3.5–8.9.
- The article's feature specification tables describe fasting glucose as **mmol/L**, with a range of 3.5–8.9; another table/feature-importance text labels fasting glucose **mg/dL** [2].

The header and some article text conflict with the values and other source tables. For this India-focused project, the approved interpretation is mmol/L, converted explicitly to the canonical mg/dL model unit. The original header and raw value are retained as provenance.

### HbA1c

- Local header: `Blood Glucose(HbA1c)`; no unit is included.
- Local values: 30–50.
- The article's feature-specification tables describe HbA1c as **mmol/mol** (30–50) and give an approximate percentage equivalence; other article tables label the feature as **%** [2].

This is an internal documentation conflict. For this India-focused project, the approved interpretation is IFCC mmol/mol, converted explicitly to NGSP %. HbA1c is not the same measurement as haemoglobin concentration in g/dL; MaternalAI's existing haemoglobin field must not be substituted.

## 6. Mapping to MaternalAI extraction and validation

The current extraction rules are in [`extraction_service.py`](../backend/app/services/extraction_service.py); Module 3 processing is in [`processing_service.py`](../backend/app/services/processing_service.py).

| Dataset field | Dataset unit/documentation | Current MaternalAI field | Mapping status and work needed |
|---|---|---|---|
| `Age` | years | `age` (years) | Direct mapping; retain as a verified input. |
| `Body Temperature(F)` | °F | `temperature` (currently extracts °C; Module 3 can convert an explicitly supplied °F value to °C) | Not directly supported end-to-end: OCR extraction currently recognizes °C only. Add explicit °F extraction and use one documented canonical unit consistently for both training and inference. |
| `Heart rate(bpm)` | bpm | `pulse` (beats/min) | Unit-compatible, but extraction recognizes “pulse,” not common “heart rate” labels. Add aliases and test them before integration. |
| `Systolic Blood Pressure(mm Hg)` | mmHg | `blood_pressure` as a combined `systolic/diastolic` string | Split the verified pair into the two dataset features in a typed model-input adapter. Do not use the combined string as one numeric feature. |
| `Diastolic Blood Pressure(mm Hg)` | mmHg | `blood_pressure` as a combined `systolic/diastolic` string | Same mapping as systolic; preserve source and unit while splitting. |
| `BMI(kg/m 2)` | kg/m² | None | Missing feature. Add explicit BMI extraction. Do not infer BMI from weight alone; deriving it requires reliable height and weight measured in a compatible context. |
| `Blood Glucose(HbA1c)` | IFCC mmol/mol in the approved interpretation | `haemoglobin` is g/dL | Separate HbA1c field; convert to NGSP % and never map total haemoglobin to HbA1c. |
| `Blood Glucose(Fasting hour-mg/dl)` | mmol/L in the approved interpretation; header conflicts | `fasting_blood_glucose` (mg/dL) | Convert explicitly to mg/dL and retain the original header/value in the preprocessing trace. |
| `Status` | Expert-assigned category | None | Training target only; never an inference feature. |
| `Patient ID`, `Name` | Identifiers | Not required for prediction | Exclude from all model features and API payloads. Keep any temporary linkage/grouping material outside the model matrix and access-controlled. |

MaternalAI also extracts gestational age, urine protein, urine glucose, weight, and haemoglobin concentration. Those fields are not among this dataset's eight stated predictors and should not be passed to a model trained on this schema. Conversely, the current report workflow may not contain every required model feature; inference must not silently invent or default missing values.

## 7. Recommended preprocessing and evaluation

1. Use the approved explicit conversions: IFCC HbA1c mmol/mol to NGSP %, and fasting glucose mmol/L to mg/dL. Do not derive labels from feature thresholds.
2. Produce a separate cleaned copy using the published 45-record rules plus the documented `INVALID_BP_ORDER` integrity rule. Preserve the original file and separate row-level exclusion-reason logs in a suitably protected local workspace.
3. Remove `Name` and `Patient ID` from the model matrix. Audit any repeated people/measurements; the local IDs are unique, but the file lacks site and time metadata, so site/time leakage cannot be audited.
4. Keep the one repeated clinical feature profile together in a single split. Normalize/validate the target categories; do not derive labels from feature thresholds.
5. Split the cleaned records before fitting preprocessing. Fit imputers, scalers, encoders, feature selection, and any resampling only on training folds. The CSV itself has no missing values, so do not add imputation without a justified deployment need.
6. Use a stratified held-out test set and compare candidate tabular models with training-only cross-validation. Report class-wise precision/recall/F1, macro-F1, balanced accuracy, confusion matrix, and calibration if probabilities will be shown. Treat high-class recall as a metric for reproducing the source label, not clinical sensitivity for a complication.
7. Since the CSV has no site or time field, do not claim external or temporal validation. Any estimate from a random holdout is internal label-reproduction performance only.
8. For eventual integration, require all dataset predictors to be present, extracted, and verified. Keep feature mapping and unit conversions in the same versioned preprocessing pipeline used for training and inference; otherwise withhold the prediction.

## 8. Historical audit decision and current status

### Historical audit decision: **NO-GO to train or integrate at that time**

Blocking items:

1. Fasting glucose unit was contradictory between the file header and source documentation.
2. HbA1c unit was contradictory across the source article; no separate authoritative dictionary was found.
3. The precise clinical rubric and reproducible process for assigning `Status` was not specified in the documentation reviewed.
4. The raw file contains identifier columns that must be kept out of modeling and protected from publication.
5. MaternalAI lacks direct extraction for BMI and HbA1c and needs Fahrenheit/heart-rate alias support; systolic/diastolic must be split.

### Current technical status

The project has approved explicit unit interpretations for this India-focused
benchmark, implemented the conversions, excluded identifiers, and prepared
deterministic leakage-safe partitions. Identical clinical profiles with
conflicting labels now fail safely. The remaining limitation is clinical, not
technical: the source labels are not independently clinically validated, so the
model remains benchmark-only and must not be integrated as a clinical predictor.
The current derived partition contains 6,039 rows after 45 published and 19
integrity exclusions.

### Conditional future use

The approved use is an **academic, non-clinical classifier that reproduces the source's existing High/Mid/Low categories**. It does not support claims about predicting specific pregnancy complications or clinical deployment. This audit did not train or evaluate a model.

## Sources

1. Hossain, M. M. *Maternal health risk data*, Mendeley Data, version 1, DOI [10.17632/ckhgtgdg4f.1](https://doi.org/10.17632/ckhgtgdg4f.1). The repository lists `Mathernal_Risk.csv` and CC BY 4.0.
2. Hossain et al. *A comprehensive maternal health risk prediction dataset from IoT-enabled medical cyber-physical systems in developing countries*, BMC Medical Informatics and Decision Making (2026), [doi:10.1186/s12911-026-03343-1](https://doi.org/10.1186/s12911-026-03343-1). See dataset specification, data cleaning, feature tables, target description, and data availability.
3. Ahmed, M. *Maternal Health Risk*, UCI Machine Learning Repository, [dataset 863](https://archive.ics.uci.edu/dataset/863/maternal+health+risk). Referenced only for distinguishing the separate 1,014-row CSV in the folder.
4. Garg et al. *Reassessing Maternal Health Risk Prediction: Duplicate-Aware Validation, Label Ambiguity, and Explainable Machine Learning* (2026), [DOI:10.51483/IJAIML.6.3.2026.1011-1022](https://doi.org/10.51483/IJAIML.6.3.2026.1011-1022). Referenced only for the separate UCI dataset's duplicate/label limitations.
