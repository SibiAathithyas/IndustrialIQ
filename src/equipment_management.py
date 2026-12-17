
from typing import Literal
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy.orm import Session

from src.auth import require_roles
from src.database import SessionLocal
from src.models import (
    Equipment,
    EquipmentOperatingConfig,
    EquipmentRuntime,
    MaintenanceSchedule,
)

router = APIRouter(tags=["Equipment Management"])

EQUIPMENT_WRITE_ROLES = (
    "Administrator",
    "Supervisor",
    "Maintenance Engineer",
)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class EquipmentCreateRequest(BaseModel):
    equipment_id: str = Field(
        min_length=2,
        max_length=50,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$"
    )
    name: str = Field(min_length=2, max_length=150)
    location: str = Field(min_length=2, max_length=150)
    temperature: float = Field(ge=0, le=1000)
    vibration: float = Field(ge=0, le=1000)
    health_score: int = Field(ge=0, le=100)
    status: Literal["Healthy", "Needs Attention", "Offline"] = "Healthy"
    risk_level: Literal["Low", "Medium", "High", "Critical"] = "Low"
    operating_frequency: Literal["Daily", "Weekly", "Monthly", "Custom"] = "Daily"
    daily_operating_hours: float = Field(default=8, gt=0, le=24)
    operating_days: list[
        Literal[
            "Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday"
        ]
    ] = Field(
        default_factory=lambda: [
            "Monday", "Tuesday", "Wednesday", "Thursday", "Friday"
        ]
    )
    maintenance_interval_value: float = Field(
        default=500, gt=0, le=1000000
    )
    maintenance_interval_unit: Literal[
        "operating_hours", "days"
    ] = "operating_hours"


class EquipmentUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=2, max_length=150)
    location: str | None = Field(default=None, min_length=2, max_length=150)
    temperature: float | None = Field(default=None, ge=0, le=1000)
    vibration: float | None = Field(default=None, ge=0, le=1000)
    health_score: int | None = Field(default=None, ge=0, le=100)
    status: Literal["Healthy", "Needs Attention", "Offline"] | None = None
    risk_level: Literal["Low", "Medium", "High", "Critical"] | None = None


def _payload(asset: Equipment):
    return {
        "asset_id": asset.equipment_id,
        "name": asset.name,
        "line": asset.location,
        "temperature_c": asset.temperature,
        "vibration_mm_s": asset.vibration,
        "health_pct": asset.health_score,
        "status": asset.status,
        "risk_level": asset.risk_level,
    }


@router.post(
    "/api/equipment",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_roles(*EQUIPMENT_WRITE_ROLES))],
)
def register_equipment(
    request: EquipmentCreateRequest,
    db: Session = Depends(get_db),
):
    equipment_id = request.equipment_id.strip().upper()

    existing = (
        db.query(Equipment)
        .filter(Equipment.equipment_id == equipment_id)
        .first()
    )

    if existing:
        raise HTTPException(
            status_code=409,
            detail=f"Equipment ID '{equipment_id}' is already registered.",
        )

    selected_days = list(dict.fromkeys(request.operating_days))

    if not selected_days:
        raise HTTPException(
            status_code=422,
            detail="Select at least one operating day.",
        )

    asset = Equipment(
        equipment_id=equipment_id,
        name=request.name.strip(),
        location=request.location.strip(),
        temperature=request.temperature,
        vibration=request.vibration,
        health_score=request.health_score,
        status=request.status,
        risk_level=request.risk_level,
    )

    db.add(asset)
    db.flush()

    operating_config = EquipmentOperatingConfig(
        equipment_id=equipment_id,
        operating_frequency=request.operating_frequency,
        daily_operating_hours=request.daily_operating_hours,
        operating_days=selected_days,
        warning_thresholds={
            "early_warning": 80,
            "urgent_warning": 85,
            "maintenance_due": 90,
        },
    )

    db.add(operating_config)

    next_service_date = None

    if request.maintenance_interval_unit == "days":
        next_service_date = (
            date.today()
            + timedelta(days=request.maintenance_interval_value)
        )

    schedule = MaintenanceSchedule(
        equipment_id=equipment_id,
        interval_value=request.maintenance_interval_value,
        interval_unit=request.maintenance_interval_unit,
        current_usage=0,
        last_service_date=None,
        next_service_date=next_service_date,
        notes="Created during equipment registration.",
    )

    db.add(schedule)

    # Initialize runtime in the registration transaction.
    runtime_created = False

    if (
        request.status != "Offline"
        and request.maintenance_interval_unit == "operating_hours"
    ):
        now = datetime.now(timezone.utc)

        runtime = (
            db.query(EquipmentRuntime)
            .filter(EquipmentRuntime.equipment_id == equipment_id)
            .first()
        )

        if runtime is None:
            db.add(
                EquipmentRuntime(
                    equipment_id=equipment_id,
                    status="Running",
                    simulation_started_at=now,
                    last_tick_at=now,
                    simulated_elapsed_seconds=0.0,
                    total_operating_seconds=0.0,
                    anchor_weekday=now.weekday(),
                )
            )

            runtime_created = True

    try:
        db.commit()
        db.refresh(asset)
    except Exception:
        db.rollback()
        raise

    return {
        "message": (
            "Equipment registered with operating configuration, "
            "maintenance schedule, and runtime initialization."
        ),
        "equipment": _payload(asset),
        "operating_configuration": {
            "operating_frequency": operating_config.operating_frequency,
            "daily_operating_hours": operating_config.daily_operating_hours,
            "operating_days": operating_config.operating_days,
            "warning_thresholds": operating_config.warning_thresholds,
        },
        "maintenance_schedule": {
            "interval_value": schedule.interval_value,
            "interval_unit": schedule.interval_unit,
            "current_usage": schedule.current_usage,
            "next_service_date": (
                schedule.next_service_date.isoformat()
                if schedule.next_service_date else None
            ),
        },
        "runtime": {
            "runtime_configured": runtime_created,
            "status": (
                "Running" if runtime_created else "Not initialized"
            ),
        },
    }


@router.patch(
    "/api/equipment/{equipment_id}",
    dependencies=[Depends(require_roles(*EQUIPMENT_WRITE_ROLES))],
)
def update_equipment(
    equipment_id: str,
    request: EquipmentUpdateRequest,
    db: Session = Depends(get_db),
):
    asset = (
        db.query(Equipment)
        .filter(Equipment.equipment_id == equipment_id)
        .first()
    )

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Equipment was not found.",
        )

    if asset.status == "Retired":
        raise HTTPException(
            status_code=409,
            detail="Retired equipment cannot be edited.",
        )

    changes = request.model_dump(exclude_unset=True)

    if not changes:
        raise HTTPException(
            status_code=400,
            detail="No equipment fields were supplied.",
        )

    for field, value in changes.items():
        if value is not None:
            setattr(
                asset,
                field,
                value.strip() if isinstance(value, str) else value,
            )

    db.commit()
    db.refresh(asset)

    return {
        "message": "Equipment updated successfully.",
        "equipment": _payload(asset),
    }


@router.delete(
    "/api/equipment/{equipment_id}",
    dependencies=[Depends(require_roles(*EQUIPMENT_WRITE_ROLES))],
)
def retire_equipment(
    equipment_id: str,
    db: Session = Depends(get_db),
):
    asset = (
        db.query(Equipment)
        .filter(Equipment.equipment_id == equipment_id)
        .first()
    )

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Equipment was not found.",
        )

    if asset.status == "Retired":
        return {
            "message": "Equipment is already retired.",
            "equipment": _payload(asset),
        }

    # Soft retirement preserves linked prediction and maintenance history.
    asset.status = "Retired"

    # Stop runtime accrual while retaining accumulated totals.
    runtime = (
        db.query(EquipmentRuntime)
        .filter(EquipmentRuntime.equipment_id == equipment_id)
        .first()
    )

    if runtime is not None:
        runtime.status = "Stopped"

    db.commit()
    db.refresh(asset)

    return {
        "message": (
            "Equipment retired. Historical records have been preserved."
        ),
        "equipment": _payload(asset),
    }
