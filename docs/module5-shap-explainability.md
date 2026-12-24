# Module 5: SHAP Explainability

Module 5 uses the saved Module 4 Random Forest artifact without retraining or
modifying it. SHAP explains how the model reproduces the existing benchmark
Low/Mid/High labels. SHAP values are not causal clinical factors, medical
recommendations, or evidence of validated pregnancy-complication prediction.

## Implementation

The isolated explainability module is
`backend/tools/maternal_risk_shap.py`. It:

- loads the saved Random Forest pipeline;
- validates the exact feature order: `age`, `temperature`, `pulse`,
  `systolic_blood_pressure`, `diastolic_blood_pressure`, `bmi`, `hba1c`,
  `fasting_blood_glucose`;
- verifies SHAP's installed output structure instead of assuming an array
  format;
- maps SHAP's model class order (`high risk`, `low risk`, `mid risk`) to the
  project order (`low risk`, `mid risk`, `high risk`);
- checks that base values plus SHAP contributions reproduce model probabilities;
- excludes patient identifiers from saved explanation outputs.

SHAP version: **0.54.1**. Matplotlib version: **3.10.7**.

## Global results

The global analysis uses the fixed validation partition. SHAP output dimensions
are `(906 samples, 8 features, 3 classes)`, with base values shaped `(906, 3)`.
Additivity was verified.

Global mean absolute SHAP values:

| Feature | Mean absolute SHAP |
|---|---:|
| Systolic blood pressure | 0.1097 |
| Temperature | 0.0792 |
| Pulse | 0.0757 |
| Diastolic blood pressure | 0.0596 |
| Fasting blood glucose | 0.0532 |
| Age | 0.0502 |
| HbA1c | 0.0479 |
| BMI | 0.0265 |

Class-specific top features are systolic blood pressure for Low and Mid risk,
and pulse for High risk. These are model associations for benchmark labels, not
clinical causation.

## Individual examples

The examples below are selected deterministically from validation predictions;
they contain no patient identifiers.

### Low Risk example

- Predicted dataset category: `low risk`
- Model probabilities: Low `1.0000`, Mid `0.0000`, High `0.0000`
- Largest contributions toward Low: systolic blood pressure `+0.1617`,
  temperature `+0.1370`, diastolic blood pressure `+0.1024`.

### Mid Risk example

- Predicted dataset category: `mid risk`
- Model probabilities: Low `0.0000`, Mid `0.9967`, High `0.0033`
- Largest contributions toward Mid: fasting blood glucose `+0.1817`, systolic
  blood pressure `+0.1571`, diastolic blood pressure `+0.1175`.

### High Risk example

- Predicted dataset category: `high risk`
- Model probabilities: Low `0.0000`, Mid `0.0067`, High `0.9933`
- Largest contributions toward High: systolic blood pressure `+0.3502`,
  diastolic blood pressure `+0.2093`, pulse `+0.0508`.
- Small contributions away from High: HbA1c `-0.0057`, fasting blood glucose
  `-0.0047`.

## Generated outputs

The run generated:

- `global_shap_bar.png`
- `class_specific_shap_bar.png`
- `high_risk_shap_beeswarm.png`
- `waterfall_low_risk.png`
- `waterfall_mid_risk.png`
- `waterfall_high_risk.png`
- `shap_global_and_individual.json`

They are stored separately from the source dataset in
`work/module5-shap`.

## Testing

The complete backend suite passes: **26 tests passed**. Tests cover SHAP
initialization, feature ordering, class mapping, output dimensions, additivity,
reproducibility, wrong-dimension rejection, saved explanation loading, and
identifier exclusion.
