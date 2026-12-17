
import os
import sys
from pathlib import Path

import joblib
import pandas as pd


# ============================================================
# Project and resource paths
# ============================================================

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# PyInstaller extracts bundled resources into sys._MEIPASS.
# During development, resources remain in the project directory.

RESOURCE_ROOT = Path(
    getattr(sys, "_MEIPASS", PROJECT_ROOT)
).resolve()

# Allow Electron or the packaging configuration to override
# the model directory when required.

configured_models_dir = os.environ.get("INDUSTRIALIQ_MODELS_DIR")

if configured_models_dir:
    MODEL_DIR = Path(configured_models_dir).expanduser().resolve()
else:
    MODEL_DIR = RESOURCE_ROOT / "models"


AI4I_MODEL_PATH = (
    MODEL_DIR / "ai4i_failure_classifier_rf_c.joblib"
)

NASA_MODEL_PATH = (
    MODEL_DIR / "nasa_fd001_rul_random_forest.joblib"
)


# ============================================================
# Load saved models
# ============================================================

def load_models():
    """Load the saved AI4I and NASA model artifacts."""

    required_models = [
        AI4I_MODEL_PATH,
        NASA_MODEL_PATH,
    ]

    missing_models = [
        str(path)
        for path in required_models
        if not path.is_file()
    ]

    if missing_models:
        raise FileNotFoundError(
            "IndustrialIQ model files are missing:\n"
            + "\n".join(missing_models)
        )

    ai4i_artifact = joblib.load(AI4I_MODEL_PATH)
    nasa_artifact = joblib.load(NASA_MODEL_PATH)

    return ai4i_artifact, nasa_artifact


# ============================================================
# AI4I machine failure prediction
# ============================================================

def predict_failure(ai4i_artifact, input_data):
    """
    Predict machine failure using the AI4I classifier.
    """

    model = ai4i_artifact["model"]
    feature_columns = ai4i_artifact["feature_columns"]
    threshold = ai4i_artifact["threshold"]

    missing_features = [
        feature
        for feature in feature_columns
        if feature not in input_data.columns
    ]

    if missing_features:
        raise ValueError(
            f"Missing required AI4I features: {missing_features}"
        )

    input_data = input_data[feature_columns]

    failure_probability = model.predict_proba(input_data)[0, 1]

    predicted_class = int(
        failure_probability >= threshold
    )

    if failure_probability < 0.20:
        risk_level = "Low"
    elif failure_probability < 0.40:
        risk_level = "Medium"
    elif failure_probability < 0.70:
        risk_level = "High"
    else:
        risk_level = "Critical"

    return {
        "failure_probability": float(failure_probability),
        "predicted_class": predicted_class,
        "prediction": (
            "Failure"
            if predicted_class == 1
            else "Normal"
        ),
        "risk_level": risk_level
    }


# ============================================================
# NASA FD001 Remaining Useful Life prediction
# ============================================================

def predict_rul(nasa_artifact, input_data):
    """
    Predict remaining useful life using the NASA FD001 model.
    """

    model = nasa_artifact["model"]
    feature_columns = nasa_artifact["feature_columns"]

    missing_features = [
        feature
        for feature in feature_columns
        if feature not in input_data.columns
    ]

    if missing_features:
        raise ValueError(
            f"Missing required NASA features: {missing_features}"
        )

    input_data = input_data[feature_columns]

    predicted_rul = model.predict(input_data)[0]

    predicted_rul = max(0.0, float(predicted_rul))

    return predicted_rul


# ============================================================
# Run module directly to verify model loading
# ============================================================

if __name__ == "__main__":

    ai4i, nasa = load_models()

    print("Models loaded successfully!")
    print()

    print("AI4I Model:")
    print("Model name:", ai4i["model_name"])
    print("Number of features:", len(ai4i["feature_columns"]))
    print("Threshold:", ai4i["threshold"])

    print()

    print("NASA Model:")
    print("Model name:", nasa["model_name"])
    print("Number of features:", len(nasa["feature_columns"]))
