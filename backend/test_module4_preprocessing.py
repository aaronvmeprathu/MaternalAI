from tools.maternal_risk_preprocessing import preprocessing_manifest, preprocess_row


def source_row():
    return {
        "Patient ID": "1",
        "Name": "Withheld",
        "Age": "28",
        "Body Temperature(F) ": "98.6",
        "Heart rate(bpm)": "80",
        "Systolic Blood Pressure(mm Hg)": "120",
        "Diastolic Blood Pressure(mm Hg)": "70",
        "BMI(kg/m 2)": "24.1",
        "Blood Glucose(HbA1c)": "42",
        "Blood Glucose(Fasting hour-mg/dl)": "5.2",
        "Status": "Low Risk",
    }


def test_preprocessing_canonicalizes_verified_fields_and_temperature():
    result = preprocess_row(source_row())
    assert result.features["temperature"] == 37.0
    assert result.features["pulse"] == 80.0
    assert result.features["systolic_blood_pressure"] == 120.0
    assert result.target == "low risk"
    assert result.training_ready is True
    assert result.withheld_features == ()
    assert result.features["hba1c"] == 5.99
    assert result.features["fasting_blood_glucose"] == 93.6
    assert result.raw_values["hba1c_ifcc_mmol_mol"] == 42.0


def test_preprocessing_manifest_keeps_training_blocked():
    manifest = preprocessing_manifest()
    assert manifest["training_ready"] is True
    assert manifest["withheld_features"] == []
    assert manifest["blocking_reasons"] == []
    assert manifest["benchmark_only"] is True
    assert manifest["clinical_use_allowed"] is False

