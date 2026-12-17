import pandas as pd

from src.model_inference import load_models, predict_failure

print("Starting inference test...")

# Load model
ai4i_artifact, nasa_artifact = load_models()
print("AI4I model loaded.")

# Load the exported sample
sample_path = r"data\ai4i_test_sample.csv"
sample = pd.read_csv(sample_path)

print("Sample loaded:", sample.shape)

# Run prediction
result = predict_failure(ai4i_artifact, sample)

print("\nPrediction Result")
print("----------------")
print("Failure probability:", round(result["failure_probability"], 4))
print("Prediction:", result["prediction"])
print("Risk level:", result["risk_level"])