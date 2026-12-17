
import asyncio
from contextlib import asynccontextmanager

import pandas as pd
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from src.model_inference import load_models, predict_failure, predict_rul
from src.database import Base, SessionLocal, engine

from src.models import (
    Equipment,
    PredictionHistory,
    MaintenanceSchedule,
    MaintenanceHistory,
    EquipmentOperatingConfig,
    EquipmentRuntime,
)

from src.maintenance import router as maintenance_router
from src.equipment_management import router as equipment_router
from src.auth import router as auth_router
from src.sensor_usage import router as sensor_usage_router
from src.equipment_usage import router as equipment_usage_router
from src.notifications import router as notifications_router

from src.runtime_simulator import (
    router as runtime_router,
    initialize_runtime_records,
    runtime_worker,
)


# ---------------------------------------------------------
# Model storage
# ---------------------------------------------------------

models = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create database tables and load both trained models."""

    # Import models before creating database tables.
    Base.metadata.create_all(bind=engine)

    ai4i_artifact, nasa_artifact = load_models()

    models["ai4i"] = ai4i_artifact
    models["nasa"] = nasa_artifact

    # Restore runtime state and start the persistent accelerated simulator.
    initialize_runtime_records()

    runtime_task = asyncio.create_task(runtime_worker())
    app.state.runtime_task = runtime_task

    try:
        yield

    finally:
        runtime_task.cancel()

        try:
            await runtime_task
        except asyncio.CancelledError:
            pass

        models.clear()


# ---------------------------------------------------------
# FastAPI application
# ---------------------------------------------------------

app = FastAPI(
    title="IndustrialIQ API",
    description="Industrial Predictive Maintenance API",
    version="1.2.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------
# Router registration
# ---------------------------------------------------------

app.include_router(maintenance_router)
app.include_router(equipment_router)
app.include_router(runtime_router)
app.include_router(auth_router)
app.include_router(sensor_usage_router)
app.include_router(equipment_usage_router)
app.include_router(notifications_router)


# ---------------------------------------------------------
# CORS configuration
# ---------------------------------------------------------

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:3001",
        "http://127.0.0.1:3001",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------
# Request schemas
# ---------------------------------------------------------

class FailurePredictionRequest(BaseModel):
    machine_type: str = Field(pattern="^[LMH]$")
    air_temperature: float = Field(gt=0)
    process_temperature: float = Field(gt=0)
    rotational_speed: float = Field(gt=0)
    torque: float = Field(ge=0)
    tool_wear: float = Field(ge=0)
    equipment_id: str | None = None


class RULPredictionRequest(BaseModel):
    """Accepts between 1 and 5 consecutive engine cycles."""

    cycles: list[dict[str, float]] = Field(
        min_length=1,
        max_length=5,
    )

    equipment_id: str | None = None


# ---------------------------------------------------------
# Equipment association validation
# ---------------------------------------------------------

def validate_equipment_id(equipment_id: str | None):
    """Validate an explicitly supplied equipment association."""

    if equipment_id is None:
        return None

    normalized_id = equipment_id.strip()

    if not normalized_id:
        raise HTTPException(
            status_code=422,
            detail=(
                "equipment_id cannot be blank. "
                "Omit it to save an unlinked prediction."
            ),
        )

    db = SessionLocal()

    try:
        equipment = (
            db.query(Equipment)
            .filter(
                Equipment.equipment_id == normalized_id
            )
            .first()
        )

        if equipment is None:
            raise HTTPException(
                status_code=404,
                detail=(
                    f"Equipment '{normalized_id}' "
                    "was not found in the equipment registry."
                ),
            )

        return equipment.equipment_id

    finally:
        db.close()


# ---------------------------------------------------------
# Prediction history helper
# ---------------------------------------------------------

def save_prediction(
    *,
    equipment_id,
    model_type,
    model_name,
    input_data,
    prediction,
    failure_probability=None,
    predicted_class=None,
    risk_level=None,
):
    """Persist a successful model inference in SQLite."""

    db = SessionLocal()

    try:
        record = PredictionHistory(
            equipment_id=equipment_id,
            model_type=model_type,
            model_name=str(model_name or "Unknown"),
            input_data=input_data,
            prediction=str(prediction),
            failure_probability=failure_probability,
            predicted_class=predicted_class,
            risk_level=risk_level,
        )

        db.add(record)
        db.commit()
        db.refresh(record)

        return record.id

    except Exception:
        db.rollback()
        raise

    finally:
        db.close()


# ---------------------------------------------------------
# Root endpoint
# ---------------------------------------------------------

@app.get("/")
def root():
    return {
        "message": "IndustrialIQ API is running",
        "status": "online",
    }


# ---------------------------------------------------------
# Health endpoint
# ---------------------------------------------------------

@app.get("/api/health")
def health_check():
    return {
        "status": "healthy",
        "models_loaded": {
            "ai4i_failure_model": "ai4i" in models,
            "nasa_rul_model": "nasa" in models,
        },
    }


# ---------------------------------------------------------
# Model information endpoint
# ---------------------------------------------------------

@app.get("/api/models")
def get_models():

    if "ai4i" not in models or "nasa" not in models:
        raise HTTPException(
            status_code=503,
            detail="Models are not loaded",
        )

    ai4i_artifact = models["ai4i"]
    nasa_artifact = models["nasa"]

    return {
        "failure_model": {
            "model_name": ai4i_artifact.get("model_name"),
            "feature_count": len(
                ai4i_artifact["feature_columns"]
            ),
            "threshold": ai4i_artifact.get("threshold"),
        },
        "rul_model": {
            "model_name": nasa_artifact.get("model_name"),
            "feature_count": len(
                nasa_artifact["feature_columns"]
            ),
            "rolling_window": nasa_artifact.get(
                "rolling_window"
            ),
            "rul_limit": nasa_artifact.get("rul_limit"),
            "dataset": nasa_artifact.get("dataset"),
        },
    }


# ---------------------------------------------------------
# Failure prediction endpoint
# ---------------------------------------------------------

@app.post("/api/predict/failure")
def failure_prediction(request: FailurePredictionRequest):

    equipment_id = validate_equipment_id(
        request.equipment_id
    )

    if "ai4i" not in models:
        raise HTTPException(
            status_code=503,
            detail="Failure prediction model is not loaded",
        )

    input_data = pd.DataFrame([{
        "Air temperature [K]": request.air_temperature,
        "Process temperature [K]": request.process_temperature,
        "Rotational speed [rpm]": request.rotational_speed,
        "Torque [Nm]": request.torque,
        "Tool wear [min]": request.tool_wear,
        "Type_L": 1 if request.machine_type == "L" else 0,
        "Type_M": 1 if request.machine_type == "M" else 0,
    }])

    try:
        result = predict_failure(
            models["ai4i"],
            input_data,
        )

        probability = result.get("failure_probability")

        probability = (
            float(probability)
            if probability is not None
            else None
        )

        predicted_class_value = result.get(
            "predicted_class"
        )

        predicted_class_value = (
            int(predicted_class_value)
            if predicted_class_value is not None
            else None
        )

        prediction_label = result.get(
            "prediction",
            result.get("predicted_label", "Unknown"),
        )

        risk_level = result.get("risk_level")

        history_id = save_prediction(
            equipment_id=equipment_id,
            model_type="Failure",
            model_name=models["ai4i"].get(
                "model_name",
                "AI4I Random Forest",
            ),
            input_data={
                "machine_type": request.machine_type,
                "air_temperature": request.air_temperature,
                "process_temperature": request.process_temperature,
                "rotational_speed": request.rotational_speed,
                "torque": request.torque,
                "tool_wear": request.tool_wear,
            },
            prediction=prediction_label,
            failure_probability=probability,
            predicted_class=predicted_class_value,
            risk_level=risk_level,
        )

        return {
            **result,
            "history_id": history_id,
            "equipment_id": equipment_id,
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"Failure prediction error: {str(error)}",
        )


# ---------------------------------------------------------
# RUL prediction endpoint
# ---------------------------------------------------------

@app.post("/api/predict/rul")
def rul_prediction(request: RULPredictionRequest):

    equipment_id = validate_equipment_id(
        request.equipment_id
    )

    if "nasa" not in models:
        raise HTTPException(
            status_code=503,
            detail="NASA RUL model is not loaded",
        )

    nasa_artifact = models["nasa"]

    selected_sensors = nasa_artifact["selected_sensors"]
    rolling_window = nasa_artifact["rolling_window"]
    feature_columns = nasa_artifact["feature_columns"]

    required_columns = selected_sensors + [
        "Operational_Setting_1",
        "Operational_Setting_2",
    ]

    for cycle_index, cycle in enumerate(request.cycles):

        missing_fields = [
            field
            for field in required_columns
            if field not in cycle
        ]

        if missing_fields:
            raise HTTPException(
                status_code=422,
                detail={
                    "cycle": cycle_index + 1,
                    "missing_fields": missing_fields,
                },
            )

    history = pd.DataFrame(
        request.cycles
    ).tail(rolling_window)

    latest_cycle = history.iloc[-1]
    features = {}

    for sensor in selected_sensors:
        features[sensor] = latest_cycle[sensor]

    for sensor in selected_sensors:

        rolling_values = history[sensor]

        features[f"{sensor}_Rolling_Mean"] = (
            rolling_values
            .rolling(
                window=rolling_window,
                min_periods=1,
            )
            .mean()
            .iloc[-1]
        )

        features[f"{sensor}_Rolling_Std"] = (
            rolling_values
            .rolling(
                window=rolling_window,
                min_periods=2,
            )
            .std()
            .fillna(0)
            .iloc[-1]
        )

    features["Operational_Setting_1"] = (
        latest_cycle["Operational_Setting_1"]
    )

    features["Operational_Setting_2"] = (
        latest_cycle["Operational_Setting_2"]
    )

    input_data = pd.DataFrame(
        [features],
        columns=feature_columns,
    )

    try:
        predicted_rul = predict_rul(
            nasa_artifact,
            input_data,
        )

        response = {
            "predicted_rul_cycles": round(
                predicted_rul,
                2,
            ),
            "input_cycles_used": len(history),
            "rolling_window": rolling_window,
            "model": nasa_artifact.get("model_name"),
        }

        history_id = save_prediction(
            equipment_id=equipment_id,
            model_type="RUL",
            model_name=nasa_artifact.get(
                "model_name",
                "NASA Random Forest",
            ),
            input_data={
                "cycles": request.cycles
            },
            prediction=(
                f'{response["predicted_rul_cycles"]} cycles'
            ),
            risk_level=None,
        )

        return {
            **response,
            "history_id": history_id,
            "equipment_id": equipment_id,
        }

    except Exception as error:
        raise HTTPException(
            status_code=500,
            detail=f"RUL prediction error: {str(error)}",
        )


# ---------------------------------------------------------
# Prediction history endpoint
# ---------------------------------------------------------

@app.get("/api/predictions/history")
def get_prediction_history(limit: int = 100):

    if limit < 1 or limit > 500:
        raise HTTPException(
            status_code=422,
            detail="limit must be between 1 and 500",
        )

    db = SessionLocal()

    try:
        records = (
            db.query(PredictionHistory)
            .order_by(
                PredictionHistory.created_at.desc(),
                PredictionHistory.id.desc(),
            )
            .limit(limit)
            .all()
        )

        total = db.query(
            PredictionHistory
        ).count()

        failure_count = (
            db.query(PredictionHistory)
            .filter(
                PredictionHistory.model_type == "Failure"
            )
            .count()
        )

        rul_count = (
            db.query(PredictionHistory)
            .filter(
                PredictionHistory.model_type == "RUL"
            )
            .count()
        )

        return {
            "data_source": "sqlite",
            "summary": {
                "total_runs": total,
                "failure_predictions": failure_count,
                "rul_predictions": rul_count,
                "latest_run": (
                    records[0].created_at.isoformat()
                    if records else None
                ),
            },
            "records": [
                {
                    "run_id": f"PR-{record.id:06d}",
                    "id": record.id,
                    "timestamp": (
                        record.created_at.isoformat()
                        if record.created_at else None
                    ),
                    "equipment_id": record.equipment_id,
                    "model_type": record.model_type,
                    "model_name": record.model_name,
                    "input_data": record.input_data,
                    "prediction": record.prediction,
                    "failure_probability": (
                        record.failure_probability
                    ),
                    "predicted_class": record.predicted_class,
                    "risk_level": record.risk_level,
                }
                for record in records
            ],
        }

    finally:
        db.close()


# ---------------------------------------------------------
# Equipment endpoint — SQLite equipment registry
# ---------------------------------------------------------

@app.get("/api/equipment")
def get_equipment():

    db = SessionLocal()

    try:
        records = db.query(Equipment).all()

        equipment = [
            {
                "asset_id": asset.equipment_id,
                "name": asset.name,
                "line": asset.location,
                "temperature_c": asset.temperature,
                "vibration_mm_s": asset.vibration,
                "health_pct": asset.health_score,
                "status": asset.status,
                "risk_level": asset.risk_level,
            }
            for asset in records
        ]

        healthy = sum(
            1
            for asset in records
            if asset.status
            and asset.status.lower() in ("healthy", "normal")
        )

        offline = sum(
            1
            for asset in records
            if asset.status
            and asset.status.lower() == "offline"
        )

        needs_attention = (
            len(records) - healthy - offline
        )

        return {
            "data_source": "sqlite",
            "summary": {
                "total": len(records),
                "healthy": healthy,
                "needs_attention": needs_attention,
                "offline": offline,
            },
            "equipment": equipment,
        }

    finally:
        db.close()
