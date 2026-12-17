from datetime import date, datetime, timedelta
import re
import math
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from src.database import SessionLocal
from src.auth import get_current_user, require_roles
from src.models import (
    Equipment,
    EquipmentRuntime,
    MaintenanceHistory,
    MaintenanceSchedule,
    PredictionHistory,
)


router = APIRouter(tags=["Preventive Maintenance"])

# Preventive-maintenance action thresholds (percentage of configured interval).
MAINTENANCE_THRESHOLDS = {"early_warning": 80, "urgent_warning": 95, "maintenance_due": 100}


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


class ScheduleRequest(BaseModel):
    interval_value: float = Field(gt=0)
    interval_unit: Literal["operating_hours", "cycles", "days", "kilometres"]
    current_usage: float = Field(default=0, ge=0)
    last_service_date: date | None = None
    next_service_date: date | None = None
    notes: str | None = None


class UsageUpdateRequest(BaseModel):
    current_usage: float = Field(ge=0)


class MaintenanceEventRequest(BaseModel):
    event_date: date
    event_type: Literal["inspection", "preventive_service", "repair", "replacement", "other"]
    description: str = Field(min_length=3, max_length=2000)
    performed_by: str | None = Field(default=None, max_length=200)
    status: Literal["Completed", "Scheduled", "Cancelled"] = "Completed"
    # Optional assessed condition of the equipment after a completed service.
    equipment_status: Literal["Healthy", "Needs Attention", "Offline"] | None = None


def _get_equipment_or_404(db: Session, equipment_id: str):
    asset = db.query(Equipment).filter(
        Equipment.equipment_id == equipment_id
    ).first()
    if not asset:
        raise HTTPException(status_code=404, detail=f"Equipment {equipment_id} was not found.")
    return asset


def _schedule_payload(
    schedule: MaintenanceSchedule | None,
    runtime: EquipmentRuntime | None = None,
):
    if schedule is None:
        return None

    lifetime_operating_hours = (
        float(runtime.total_operating_seconds or 0.0) / 3600.0
        if runtime is not None else None
    )
    # The runtime total is lifetime usage and never resets. Subtracting the
    # current maintenance meter gives the lifetime-hour reading at the last
    # service/reset point without adding another database column.
    last_service_operating_hours = None
    next_service_operating_hours = None
    if schedule.interval_unit == "operating_hours" and lifetime_operating_hours is not None:
        last_service_operating_hours = max(
            0.0, lifetime_operating_hours - float(schedule.current_usage or 0.0)
        )
        next_service_operating_hours = last_service_operating_hours + float(schedule.interval_value)

    usage_progress = (
        (schedule.current_usage / schedule.interval_value) * 100
        if schedule.interval_value > 0 else 0.0
    )
    progress = min(100.0, usage_progress)

    # Calendar-day schedules progress with elapsed calendar time; meter-based
    # schedules progress with the recorded usage counter.
    due_date = None
    if schedule.interval_unit == "days" and schedule.next_service_date is not None:
        due_date = schedule.next_service_date - timedelta(
            days=math.ceil(schedule.interval_value * (1 - MAINTENANCE_THRESHOLDS["maintenance_due"] / 100))
        )
        start_date = schedule.last_service_date
        if start_date is None and schedule.created_at is not None:
            start_date = schedule.created_at.date()
        if start_date is not None:
            elapsed_days = max(0, (date.today() - start_date).days)
            progress = min(100.0, (elapsed_days / schedule.interval_value) * 100)

    remaining = max(0.0, schedule.interval_value - schedule.current_usage)
    due_usage = schedule.interval_value * (MAINTENANCE_THRESHOLDS["maintenance_due"] / 100)
    remaining_until_due = max(0.0, due_usage - schedule.current_usage)
    date_is_due = due_date is not None and due_date <= date.today()
    if progress >= MAINTENANCE_THRESHOLDS["maintenance_due"] or date_is_due:
        maintenance_status = "Maintenance Due"
    elif progress >= MAINTENANCE_THRESHOLDS["urgent_warning"]:
        maintenance_status = "Urgent Warning"
    elif progress >= MAINTENANCE_THRESHOLDS["early_warning"]:
        maintenance_status = "Early Warning"
    else:
        maintenance_status = "Normal"

    return {
        "id": schedule.id,
        "equipment_id": schedule.equipment_id,
        "interval_value": schedule.interval_value,
        "interval_unit": schedule.interval_unit,
        "current_usage": schedule.current_usage,
        "lifetime_operating_hours": round(lifetime_operating_hours, 2) if lifetime_operating_hours is not None else None,
        "last_service_operating_hours": round(last_service_operating_hours, 2) if last_service_operating_hours is not None else None,
        "next_service_operating_hours": round(next_service_operating_hours, 2) if next_service_operating_hours is not None else None,
        "progress_pct": round(progress, 1),
        "remaining_usage": round(remaining, 2),
        "maintenance_due_usage": round(due_usage, 2),
        "remaining_until_maintenance_due": round(remaining_until_due, 2),
        "maintenance_due_date": due_date.isoformat() if due_date else None,
        "maintenance_status": maintenance_status,
        "warning_thresholds": MAINTENANCE_THRESHOLDS,
        "is_due": schedule.current_usage >= due_usage or date_is_due,
        "last_service_date": schedule.last_service_date.isoformat() if schedule.last_service_date else None,
        "next_service_date": schedule.next_service_date.isoformat() if schedule.next_service_date else None,
        "notes": schedule.notes,
        "updated_at": schedule.updated_at.isoformat() if schedule.updated_at else None,
    }


def _history_payload(event: MaintenanceHistory):
    return {
        "id": event.id,
        "equipment_id": event.equipment_id,
        "event_date": event.event_date.isoformat(),
        "event_type": event.event_type,
        "description": event.description,
        "performed_by": event.performed_by,
        "status": event.status,
        "created_at": event.created_at.isoformat() if event.created_at else None,
    }


@router.get(
    "/api/equipment/{equipment_id}/maintenance",
    dependencies=[Depends(get_current_user)],
)
def get_equipment_maintenance(
    equipment_id: str,
    db: Session = Depends(get_db),
):
    _get_equipment_or_404(db, equipment_id)

    schedule = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.equipment_id == equipment_id
    ).first()
    runtime = db.query(EquipmentRuntime).filter(
        EquipmentRuntime.equipment_id == equipment_id
    ).first()

    history = (
        db.query(MaintenanceHistory)
        .filter(MaintenanceHistory.equipment_id == equipment_id)
        # created_at reflects when the event was actually recorded; event_date
        # is user-entered and may be earlier/later than the recording time.
        .order_by(MaintenanceHistory.created_at.desc(), MaintenanceHistory.id.desc())
        .all()
    )

    previous_service = next(
        (
            event for event in history
            if event.status == "Completed"
            and event.event_type in ("preventive_service", "repair", "replacement")
        ),
        None,
    )

    return {
        "equipment_id": equipment_id,
        "schedule_configured": schedule is not None,
        "schedule": _schedule_payload(schedule, runtime),
        "previous_service": _history_payload(previous_service) if previous_service else None,
        "history": [_history_payload(event) for event in history],
        "data_note": (
            "Usage progress reflects manually supplied meter readings. "
            "It is not live telemetry unless connected to a real data source."
        ),
    }


@router.put(
    "/api/equipment/{equipment_id}/maintenance/schedule",
    dependencies=[
        Depends(require_roles("Administrator", "Supervisor", "Maintenance Engineer"))
    ],
)
def upsert_maintenance_schedule(
    equipment_id: str,
    request: ScheduleRequest,
    db: Session = Depends(get_db),
):
    _get_equipment_or_404(db, equipment_id)

    schedule = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.equipment_id == equipment_id
    ).first()

    if schedule is None:
        schedule = MaintenanceSchedule(equipment_id=equipment_id)
        db.add(schedule)

    schedule.interval_value = request.interval_value
    schedule.interval_unit = request.interval_unit
    schedule.current_usage = request.current_usage
    schedule.last_service_date = request.last_service_date
    schedule.next_service_date = request.next_service_date
    schedule.notes = request.notes

    db.commit()
    db.refresh(schedule)
    runtime = db.query(EquipmentRuntime).filter(
        EquipmentRuntime.equipment_id == equipment_id
    ).first()

    return {
        "message": "Maintenance schedule saved.",
        "schedule": _schedule_payload(schedule, runtime),
    }


@router.patch(
    "/api/equipment/{equipment_id}/maintenance/usage",
    dependencies=[
        Depends(require_roles("Administrator", "Supervisor", "Maintenance Engineer"))
    ],
)
def update_maintenance_usage(
    equipment_id: str,
    request: UsageUpdateRequest,
    db: Session = Depends(get_db),
):
    _get_equipment_or_404(db, equipment_id)

    schedule = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.equipment_id == equipment_id
    ).first()

    if schedule is None:
        raise HTTPException(
            status_code=409,
            detail="Configure a maintenance schedule before updating its usage.",
        )

    schedule.current_usage = request.current_usage
    db.commit()
    db.refresh(schedule)
    runtime = db.query(EquipmentRuntime).filter(
        EquipmentRuntime.equipment_id == equipment_id
    ).first()

    return {
        "message": "Maintenance usage updated.",
        "schedule": _schedule_payload(schedule, runtime),
    }


@router.get(
    "/api/equipment/{equipment_id}/maintenance/history",
    dependencies=[Depends(get_current_user)],
)
def get_maintenance_history(
    equipment_id: str,
    db: Session = Depends(get_db),
):
    _get_equipment_or_404(db, equipment_id)

    history = (
        db.query(MaintenanceHistory)
        .filter(MaintenanceHistory.equipment_id == equipment_id)
        .order_by(MaintenanceHistory.created_at.desc(), MaintenanceHistory.id.desc())
        .all()
    )

    return {
        "equipment_id": equipment_id,
        "count": len(history),
        "history": [_history_payload(event) for event in history],
    }


@router.post(
    "/api/equipment/{equipment_id}/maintenance/history",
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(require_roles("Administrator", "Supervisor", "Maintenance Engineer"))
    ],
)
def create_maintenance_event(
    equipment_id: str,
    request: MaintenanceEventRequest,
    db: Session = Depends(get_db),
):
    asset = _get_equipment_or_404(db, equipment_id)

    event = MaintenanceHistory(
        equipment_id=equipment_id,
        event_date=request.event_date,
        event_type=request.event_type,
        description=request.description,
        performed_by=request.performed_by,
        status=request.status,
    )
    db.add(event)

    schedule = db.query(MaintenanceSchedule).filter(
        MaintenanceSchedule.equipment_id == equipment_id
    ).first()

    # A completed preventive service resets the usage counter and advances
    # the calendar due date only when the schedule uses calendar days.
    if request.status == "Completed" and request.event_type == "preventive_service":
        if schedule:
            schedule.last_service_date = request.event_date
            schedule.current_usage = 0

            if schedule.interval_unit == "days":
                schedule.next_service_date = (
                    request.event_date + timedelta(days=round(schedule.interval_value))
                )

        # A service does not automatically mean the asset is healthy.
        # Apply the condition explicitly assessed and submitted by the user.
        if request.equipment_status is not None:
            asset.status = request.equipment_status

    db.commit()
    db.refresh(event)

    if schedule:
        db.refresh(schedule)
    runtime = db.query(EquipmentRuntime).filter(
        EquipmentRuntime.equipment_id == equipment_id
    ).first()

    return {
        "message": "Maintenance event recorded.",
        "event": _history_payload(event),
        "equipment_status": asset.status,
        "schedule": _schedule_payload(schedule, runtime),
    }

# ---------------------------------------------------------
# Maintenance decision engine — dashboard overview
# ---------------------------------------------------------

# These are initial, configurable business rules. They are not certified
# operating limits and must be calibrated before production use.
HEALTH_THRESHOLDS = {"critical": 50, "high": 70, "watch": 85}
FAILURE_THRESHOLDS = {"critical": 0.70, "high": 0.40, "watch": 0.20}
RUL_THRESHOLDS = {"critical": 20, "high": 60, "watch": 100}


def _health_points(health_score: float) -> int:
    """Convert a 0–100 equipment health score into 0–40 priority points."""
    if health_score <= HEALTH_THRESHOLDS["critical"]:
        return 40
    if health_score <= HEALTH_THRESHOLDS["high"]:
        return 30
    if health_score <= HEALTH_THRESHOLDS["watch"]:
        return 15
    return 0


def _failure_points(probability: float | None) -> int:
    """Convert a valid 0–1 failure probability into 0–35 points."""
    if probability is None:
        return 0
    if probability >= FAILURE_THRESHOLDS["critical"]:
        return 35
    if probability >= FAILURE_THRESHOLDS["high"]:
        return 25
    if probability >= FAILURE_THRESHOLDS["watch"]:
        return 12
    return 0


def _rul_points(rul_cycles: float | None) -> int:
    """Convert a NASA RUL estimate in cycles into 0–25 points."""
    if rul_cycles is None:
        return 0
    if rul_cycles <= RUL_THRESHOLDS["critical"]:
        return 25
    if rul_cycles <= RUL_THRESHOLDS["high"]:
        return 15
    if rul_cycles <= RUL_THRESHOLDS["watch"]:
        return 7
    return 0


def _parse_rul_cycles(prediction: str | None) -> float | None:
    """Read the numeric cycle estimate from strings such as '18.0 cycles'."""
    if not prediction:
        return None
    match = re.search(r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)", str(prediction))
    if not match:
        return None
    try:
        value = float(match.group(0))
        return value if value >= 0 else None
    except (TypeError, ValueError):
        return None


def _latest_prediction_by_type(records: list[PredictionHistory]):
    """Return latest linked Failure and RUL records; never use unlinked rows."""
    latest = {"failure": None, "rul": None}
    for record in records:
        model_type = (record.model_type or "").strip().lower()
        key = "failure" if model_type == "failure" else "rul" if model_type == "rul" else None
        if key and latest[key] is None:
            latest[key] = record
    return latest


def _schedule_is_due(schedule: MaintenanceSchedule | None, today: date) -> bool:
    if schedule is None:
        return False
    due_usage = schedule.interval_value * (MAINTENANCE_THRESHOLDS["maintenance_due"] / 100)
    usage_due = schedule.interval_value > 0 and schedule.current_usage >= due_usage
    date_due = False
    if schedule.interval_unit == "days" and schedule.next_service_date is not None:
        due_date = schedule.next_service_date - timedelta(
            days=math.ceil(schedule.interval_value * (1 - MAINTENANCE_THRESHOLDS["maintenance_due"] / 100))
        )
        date_due = due_date <= today
    return bool(usage_due or date_due)


def _decision_for_equipment(
    asset: Equipment,
    latest_predictions: dict,
    schedule: MaintenanceSchedule | None,
    today: date,
):
    health = max(0.0, min(100.0, float(asset.health_score or 0)))
    health_points = _health_points(health)

    failure_record = latest_predictions.get("failure")
    failure_probability = None
    if failure_record is not None and failure_record.failure_probability is not None:
        candidate = float(failure_record.failure_probability)
        # The database field is a probability, not a percentage. Ignore values
        # outside [0, 1] rather than silently rescaling ambiguous data.
        if 0.0 <= candidate <= 1.0:
            failure_probability = candidate
    failure_points = _failure_points(failure_probability)

    rul_record = latest_predictions.get("rul")
    rul_cycles = _parse_rul_cycles(rul_record.prediction) if rul_record else None
    rul_points = _rul_points(rul_cycles)

    priority_score = min(100, health_points + failure_points + rul_points)
    reasons = []
    if health <= HEALTH_THRESHOLDS["critical"]:
        reasons.append(f"Equipment health is {health:.0f}%, within the critical health band (≤{HEALTH_THRESHOLDS['critical']}%).")
    elif health <= HEALTH_THRESHOLDS["high"]:
        reasons.append(f"Equipment health is {health:.0f}%, within the high-attention band (≤{HEALTH_THRESHOLDS['high']}%).")
    elif health <= HEALTH_THRESHOLDS["watch"]:
        reasons.append(f"Equipment health is {health:.0f}%, within the watch band (≤{HEALTH_THRESHOLDS['watch']}%).")
    else:
        reasons.append(f"Equipment health is {health:.0f}%, above the configured watch threshold.")

    if failure_probability is not None:
        reasons.append(f"Latest linked failure-model probability: {failure_probability:.1%}.")
    elif failure_record is not None:
        reasons.append("Latest linked failure prediction has no valid 0–1 probability; it was not scored.")

    if rul_cycles is not None:
        reasons.append(f"Latest linked NASA RUL estimate: {rul_cycles:g} operating cycles.")

    registry_risk = (asset.risk_level or "").strip().lower()
    if registry_risk in ("critical", "high"):
        reasons.append(f"Equipment registry currently labels risk as {asset.risk_level}.")
    elif (asset.status or "").strip().lower() in ("needs attention", "warning"):
        reasons.append(f"Equipment registry status is {asset.status}.")

    schedule_payload = _schedule_payload(schedule)
    schedule_due = _schedule_is_due(schedule, today)
    schedule_progress = schedule_payload["progress_pct"] if schedule_payload else None
    if schedule_due:
        reasons.append("The preventive-maintenance schedule is due or overdue.")
    elif schedule_progress is not None and schedule_progress >= MAINTENANCE_THRESHOLDS["urgent_warning"]:
        reasons.append(f"Preventive-maintenance interval is {schedule_progress:.0f}% consumed; urgent service planning is required (maintenance due at {MAINTENANCE_THRESHOLDS['maintenance_due']}%).")
    elif schedule_progress is not None and schedule_progress >= MAINTENANCE_THRESHOLDS["early_warning"]:
        reasons.append(f"Preventive-maintenance interval is {schedule_progress:.0f}% consumed; begin planning the upcoming service window.")

    # Urgency is a categorical action band. Existing registry risk and an
    # overdue schedule can raise urgency without changing the model-based score.
    if (
        priority_score >= 70
        or health <= HEALTH_THRESHOLDS["critical"]
        or (failure_probability is not None and failure_probability >= FAILURE_THRESHOLDS["critical"])
        or (rul_cycles is not None and rul_cycles <= RUL_THRESHOLDS["critical"])
    ):
        urgency = "Critical"
    elif (
        priority_score >= 40
        or health <= HEALTH_THRESHOLDS["high"]
        or (failure_probability is not None and failure_probability >= FAILURE_THRESHOLDS["high"])
        or (rul_cycles is not None and rul_cycles <= RUL_THRESHOLDS["high"])
        or registry_risk in ("critical", "high")
        or schedule_due
        or (schedule_progress is not None and schedule_progress >= MAINTENANCE_THRESHOLDS["urgent_warning"])
    ):
        urgency = "High"
    elif (
        priority_score >= 15
        or health <= HEALTH_THRESHOLDS["watch"]
        or (failure_probability is not None and failure_probability >= FAILURE_THRESHOLDS["watch"])
        or (rul_cycles is not None and rul_cycles <= RUL_THRESHOLDS["watch"])
        or (schedule_progress is not None and schedule_progress >= MAINTENANCE_THRESHOLDS["early_warning"])
        or (asset.status or "").strip().lower() in ("needs attention", "warning")
    ):
        urgency = "Watch"
    else:
        urgency = "Low"

    action_by_urgency = {
        "Critical": "Arrange immediate maintenance inspection",
        "High": "Schedule a priority maintenance inspection",
        "Watch": "Increase monitoring and plan the next service window",
        "Low": "Continue routine monitoring",
    }
    recommendation_by_urgency = {
        "Critical": "Review the equipment condition promptly and confirm the required corrective action with a qualified maintenance engineer.",
        "High": "Prioritise an inspection and review the latest model evidence before the next planned operating window.",
        "Watch": "Monitor condition trends and ensure preventive service is planned before the next due point.",
        "Low": "No elevated condition was identified by the current rules. Continue normal monitoring and scheduled maintenance.",
    }

    prediction_records_used = int(failure_record is not None) + int(rul_record is not None)
    return {
        "equipment_id": asset.equipment_id,
        "name": asset.name,
        "location": asset.location,
        "health_score": round(health, 1),
        "health_pct": round(health, 1),
        "maintenance_urgency": urgency,
        "priority_score": priority_score,
        "score_components": {
            "health_points": health_points,
            "failure_probability_points": failure_points,
            "rul_points": rul_points,
            "maximum_points": 100,
        },
        "failure_probability": failure_probability,
        "rul_cycles": rul_cycles,
        "latest_failure_prediction_at": failure_record.created_at.isoformat() if failure_record and failure_record.created_at else None,
        "latest_rul_prediction_at": rul_record.created_at.isoformat() if rul_record and rul_record.created_at else None,
        "schedule": schedule_payload,
        "schedule_due": schedule_due,
        "maintenance_status": schedule_payload["maintenance_status"] if schedule_payload else "Not Configured",
        "recommended_action": (
            "Arrange preventive maintenance now" if schedule_due else action_by_urgency[urgency]
        ),
        "recommendation": recommendation_by_urgency[urgency],
        "reasons": reasons,
        "linked_prediction_records_used": prediction_records_used,
    }


@router.get(
    "/api/maintenance/overview",
    dependencies=[Depends(get_current_user)],
)
def get_maintenance_overview(db: Session = Depends(get_db)):
    """Build the dashboard queue from equipment and linked persisted evidence."""
    today = date.today()
    equipment_records = (
        db.query(Equipment)
        .filter(Equipment.status != "Retired")
        .order_by(Equipment.equipment_id.asc())
        .all()
    )
    equipment_ids = [asset.equipment_id for asset in equipment_records]

    schedules = {}
    if equipment_ids:
        for schedule in db.query(MaintenanceSchedule).filter(
            MaintenanceSchedule.equipment_id.in_(equipment_ids)
        ).all():
            schedules[schedule.equipment_id] = schedule

    # Only explicitly linked predictions are eligible. Null/unlinked history
    # records are deliberately excluded and never attributed to an asset.
    predictions_by_equipment = {equipment_id: [] for equipment_id in equipment_ids}
    if equipment_ids:
        linked_records = (
            db.query(PredictionHistory)
            .filter(PredictionHistory.equipment_id.in_(equipment_ids))
            .order_by(PredictionHistory.created_at.desc(), PredictionHistory.id.desc())
            .all()
        )
        for record in linked_records:
            predictions_by_equipment[record.equipment_id].append(record)

    queue = []
    for asset in equipment_records:
        latest = _latest_prediction_by_type(predictions_by_equipment[asset.equipment_id])
        queue.append(
            _decision_for_equipment(
                asset=asset,
                latest_predictions=latest,
                schedule=schedules.get(asset.equipment_id),
                today=today,
            )
        )

    urgency_order = {"Critical": 0, "High": 1, "Watch": 2, "Low": 3}
    queue.sort(key=lambda item: (
        urgency_order[item["maintenance_urgency"]],
        -item["priority_score"],
        item["equipment_id"],
    ))

    counts = {
        level.lower(): sum(1 for item in queue if item["maintenance_urgency"] == level)
        for level in ("Critical", "High", "Watch", "Low")
    }
    alerts = []
    for item in queue:
        if item["maintenance_urgency"] in ("Critical", "High"):
            alerts.append({
                "equipment_id": item["equipment_id"],
                "name": item["name"],
                "maintenance_urgency": item["maintenance_urgency"],
                "message": item["recommended_action"] + ". " + " ".join(item["reasons"]),
                "priority_score": item["priority_score"],
            })

    linked_predictions_used = sum(item["linked_prediction_records_used"] for item in queue)
    return {
        "data_source": "sqlite",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "summary": {
            "total_equipment": len(queue),
            "critical": counts["critical"],
            "high": counts["high"],
            "watch": counts["watch"],
            "low": counts["low"],
            "alerts": len(alerts),
            "linked_prediction_records_used": linked_predictions_used,
        },
        "maintenance_queue": queue,
        "alerts": alerts,
        "methodology": {
            "health_score_thresholds": "Critical ≤50%; High ≤70%; Watch ≤85%; otherwise Low. Health contributes up to 40 points.",
            "failure_probability_thresholds": "Critical ≥70%; High ≥40%; Watch ≥20%; otherwise no probability points. Valid range is 0–1. Failure probability contributes up to 35 points.",
            "rul_thresholds": "Critical ≤20 cycles; High ≤60 cycles; Watch ≤100 cycles; otherwise no RUL points. NASA RUL contributes up to 25 points.",
            "maintenance_interval_thresholds": "Early Warning at 80%; Urgent Warning at 95%; Maintenance Due at 100% of the configured maintenance interval. The original configured interval is retained.",
            "association_rule": "Only the latest Failure and RUL prediction records explicitly linked to the same equipment_id are considered. Unlinked records are excluded.",
            "score_note": "Priority score is a rule-based index (0–100), not a failure probability. Missing model signals contribute no points. Registry risk and overdue schedule may raise the urgency category without changing the score. Maintenance interval consumption is reported separately and is not treated as health or failure probability.",
        },
    }

