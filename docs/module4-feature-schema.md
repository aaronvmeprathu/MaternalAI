# Module 4 Feature Schema and Unit Policy

This is the canonical mapping between `Mathernal_Risk.csv` and MaternalAI model
inputs. It is intentionally separate from the OCR extraction schema because the
dataset contains fields that are not currently extracted by MaternalAI.

| Source column | Canonical key | Canonical unit | Status | Model use |
|---|---|---|---|---|
| `Age` | `age` | years | verified | allowed |
| `Body Temperature(F)` | `temperature` | °C | explicit conversion required | allowed after conversion |
| `Heart rate(bpm)` | `pulse` | beats/min | verified | allowed |
| `Systolic Blood Pressure(mm Hg)` | `systolic_blood_pressure` | mmHg | verified | allowed |
| `Diastolic Blood Pressure(mm Hg)` | `diastolic_blood_pressure` | mmHg | verified | allowed |
| `BMI(kg/m 2)` | `bmi` | kg/m² | verified | allowed when explicitly available |
| `Blood Glucose(HbA1c)` | `hba1c` | % | source treated as IFCC mmol/mol; explicit conversion | allowed after conversion |
| `Blood Glucose(Fasting hour-mg/dl)` | `fasting_blood_glucose` | mg/dL | source values treated as mmol/L; explicit conversion | allowed after conversion |
| `Status` | `status` | — | approved benchmark label contract | target only; never a clinical diagnosis |

`Patient ID` and `Name` are identifiers and are excluded from model inputs.

## Unit policy

- Fahrenheit temperature may be converted to Celsius only when the source unit
  is explicit. The conversion must be recorded in the preprocessing trace.
- Fasting glucose source values are converted from mmol/L to mg/dL using
  `mg/dL = mmol/L * 18.0`. The source header is retained as provenance because
  it incorrectly says mg/dl.
- HbA1c source values are converted from IFCC mmol/mol to NGSP % using
  `% = (0.09148 * mmol/mol) + 2.152`.
- HbA1c must never be mapped to MaternalAI's haemoglobin field (`g/dL`).
- Systolic and diastolic blood pressure are separate model features; the
  combined OCR string is not a model feature.
- Missing model inputs must cause prediction withholding. The pipeline must not
  invent defaults or silently substitute unrelated extracted fields.
- Systolic blood pressure must be greater than diastolic blood pressure. Rows
  that fail this integrity check are excluded with `INVALID_BP_ORDER`; values
  are never swapped or imputed.

The implementation is in `backend/tools/maternal_risk_schema.py`. This schema
supports the approved benchmark task; clinical-use limitations and dataset
provenance cautions remain in force.

The conservative preprocessing adapter is
`backend/tools/maternal_risk_preprocessing.py`. It canonicalizes the verified
fields and converts the three non-project units explicitly. It still returns
`training_ready: true` for the approved benchmark task. Clinical use remains
disallowed because the source labels are not independently clinically validated.

## Leakage-safe split preparation

`backend/tools/maternal_risk_splits.py` prepares deterministic split assignments
for retained rows without training a model or writing patient identifiers and
clinical values to the split output. It applies the audit exclusions, stratifies
by the current `Status` values, and keeps repeated clinical feature profiles in
one partition so a profile cannot cross train, validation, and test.

The output contains only source-row references, target labels, split names, and
opaque profile-group hashes. It fails safely if an identical clinical profile
has conflicting target labels. The source CSV is never modified.

## Target-label contract

MaternalAI Module 4 performs **dataset-based benchmark classification** of the
existing `Low`, `Mid`, and `High` risk labels in `Mathernal_Risk.csv`. The
original labels are retained as the target and are not independently clinically
validated. Model metrics therefore measure reproduction of this dataset's label
patterns only; they must not be presented as clinical accuracy, diagnosis, or
prediction of a specific pregnancy complication.

