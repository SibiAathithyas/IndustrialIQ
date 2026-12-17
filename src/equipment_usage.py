
"""Equipment Usage Analytics API for IndustrialIQ.

Provides daily, weekly, monthly and lifetime equipment usage.

Reporting dates default to the latest simulated timestamp in
the runtime log, rather than the actual system date.
"""

from datetime import date, datetime, time, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.database import SessionLocal
from src.models import (
    Equipment,
    EquipmentRuntime,
    EquipmentRuntimeLog,
    MaintenanceSchedule,
)

router = APIRouter(tags=["Equipment Usage"])


def _get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _get_reporting_date(db: Session) -> date:
    """Use the latest simulated log date as the reporting date."""

    latest_timestamp = (
        db.query(func.max(EquipmentRuntimeLog.simulated_at))
        .scalar()
    )

    if latest_timestamp is not None:
        return latest_timestamp.date()

    # Fallback when no historical runtime logs exist.
    return datetime.now(timezone.utc).date()


def _get_period_range(period: str, reference_date: date):
    """Return start and exclusive end dates for a reporting period."""

    if period == "daily":
        start_date = reference_date
        end_date = start_date + timedelta(days=1)

    elif period == "weekly":
        start_date = reference_date - timedelta(
            days=reference_date.weekday()
        )
        end_date = start_date + timedelta(days=7)

    elif period == "monthly":
        start_date = reference_date.replace(day=1)

        if start_date.month == 12:
            end_date = date(start_date.year + 1, 1, 1)
        else:
            end_date = date(
                start_date.year,
                start_date.month + 1,
                1,
            )

    else:
        raise ValueError("Unsupported reporting period.")

    return start_date, end_date


def _get_usage_by_equipment(
    db: Session,
    start_date: date,
    end_date: date,
):
    """Aggregate historical operating seconds by equipment."""

    start_datetime = datetime.combine(
        start_date,
        time.min,
        tzinfo=timezone.utc,
    )

    end_datetime = datetime.combine(
        end_date,
        time.min,
        tzinfo=timezone.utc,
    )

    results = (
        db.query(
            EquipmentRuntimeLog.equipment_id,
            func.sum(
                EquipmentRuntimeLog.operating_seconds
            ).label("total_seconds"),
        )
        .filter(
            EquipmentRuntimeLog.simulated_at >= start_datetime
        )
        .filter(
            EquipmentRuntimeLog.simulated_at < end_datetime
        )
        .group_by(EquipmentRuntimeLog.equipment_id)
        .all()
    )

    return {
        row.equipment_id: float(row.total_seconds or 0)
        for row in results
    }


def _get_equipment_details(db: Session):
    """Fetch equipment, runtime and maintenance information."""

    return (
        db.query(
            Equipment,
            EquipmentRuntime,
            MaintenanceSchedule,
        )
        .outerjoin(
            EquipmentRuntime,
            EquipmentRuntime.equipment_id
            == Equipment.equipment_id,
        )
        .outerjoin(
            MaintenanceSchedule,
            MaintenanceSchedule.equipment_id
            == Equipment.equipment_id,
        )
        .all()
    )


def _build_usage_item(
    asset,
    runtime,
    schedule,
    period_seconds,
):
    """Build a consistent equipment usage response."""

    lifetime_seconds = (
        float(runtime.total_operating_seconds or 0)
        if runtime else 0.0
    )

    period_hours = period_seconds / 3600.0
    lifetime_hours = lifetime_seconds / 3600.0

    interval_hours = None
    maintenance_usage = None
    maintenance_remaining = None
    maintenance_percentage = None

    if schedule:
        maintenance_usage = float(
            schedule.current_usage or 0
        )

        if schedule.interval_unit == "operating_hours":
            interval_hours = float(schedule.interval_value)

            maintenance_remaining = max(
                0.0,
                interval_hours - maintenance_usage,
            )

            if interval_hours > 0:
                maintenance_percentage = round(
                    min(
                        100.0,
                        maintenance_usage / interval_hours * 100,
                    ),
                    2,
                )

    return {
        "equipment_id": asset.equipment_id,
        "equipment_name": asset.name,
        "location": asset.location,
        "equipment_status": asset.status,
        "period_operating_hours": round(
            period_hours, 3
        ),
        "lifetime_operating_hours": round(
            lifetime_hours, 3
        ),
        "maintenance": {
            "interval_unit": (
                schedule.interval_unit if schedule else None
            ),
            "interval_hours": interval_hours,
            "current_usage": maintenance_usage,
            "remaining_hours": (
                round(maintenance_remaining, 3)
                if maintenance_remaining is not None
                else None
            ),
            "usage_percentage": maintenance_percentage,
            "last_service_date": (
                schedule.last_service_date.isoformat()
                if schedule and schedule.last_service_date
                else None
            ),
            "next_service_date": (
                schedule.next_service_date.isoformat()
                if schedule and schedule.next_service_date
                else None
            ),
        },
    }


def _build_period_response(
    db: Session,
    period: str,
    reference_date: date,
):
    """Build analytics for a selected reporting period."""

    start_date, end_date = _get_period_range(
        period,
        reference_date,
    )

    usage_map = _get_usage_by_equipment(
        db,
        start_date,
        end_date,
    )

    equipment_rows = _get_equipment_details(db)

    items = []

    for asset, runtime, schedule in equipment_rows:
        seconds = usage_map.get(
            asset.equipment_id, 0.0
        )

        items.append(
            _build_usage_item(
                asset,
                runtime,
                schedule,
                seconds,
            )
        )

    total_period_hours = sum(
        item["period_operating_hours"]
        for item in items
    )

    total_lifetime_hours = sum(
        item["lifetime_operating_hours"]
        for item in items
    )

    return {
        "period": period,
        "reference_date": reference_date.isoformat(),
        "start_date": start_date.isoformat(),
        "end_date_exclusive": end_date.isoformat(),
        "data_source": "equipment_runtime_logs",
        "simulation_mode": (
            "SIMULATED — not physical sensor telemetry"
        ),
        "summary": {
            "total_equipment": len(items),
            "equipment_with_usage": sum(
                1 for item in items
                if item["period_operating_hours"] > 0
            ),
            "total_operating_hours": round(
                total_period_hours, 3
            ),
            "total_lifetime_operating_hours": round(
                total_lifetime_hours, 3
            ),
        },
        "equipment": items,
    }


# ---------------------------------------------------------
# Overall Equipment Usage Overview
# ---------------------------------------------------------

@router.get("/api/usage/equipment/overview")
def get_equipment_usage_overview(
    db: Session = Depends(_get_db),
):

    reporting_date = _get_reporting_date(db)

    daily_start, daily_end = _get_period_range(
        "daily", reporting_date
    )

    weekly_start, weekly_end = _get_period_range(
        "weekly", reporting_date
    )

    monthly_start, monthly_end = _get_period_range(
        "monthly", reporting_date
    )

    daily_usage = _get_usage_by_equipment(
        db, daily_start, daily_end
    )

    weekly_usage = _get_usage_by_equipment(
        db, weekly_start, weekly_end
    )

    monthly_usage = _get_usage_by_equipment(
        db, monthly_start, monthly_end
    )

    equipment_rows = _get_equipment_details(db)

    equipment_items = []

    for asset, runtime, schedule in equipment_rows:

        daily_seconds = daily_usage.get(
            asset.equipment_id, 0.0
        )

        weekly_seconds = weekly_usage.get(
            asset.equipment_id, 0.0
        )

        monthly_seconds = monthly_usage.get(
            asset.equipment_id, 0.0
        )

        item = _build_usage_item(
            asset,
            runtime,
            schedule,
            monthly_seconds,
        )

        item["daily_operating_hours"] = round(
            daily_seconds / 3600.0, 3
        )

        item["weekly_operating_hours"] = round(
            weekly_seconds / 3600.0, 3
        )

        equipment_items.append(item)

    lifetime_total = sum(
        item["lifetime_operating_hours"]
        for item in equipment_items
    )

    return {
        "data_source": "sqlite",
        "reporting_date": reporting_date.isoformat(),
        "simulation_mode": (
            "SIMULATED — not physical sensor telemetry"
        ),
        "as_of": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "total_equipment": len(equipment_items),
            "running_equipment": sum(
                1 for asset, runtime, schedule in equipment_rows
                if runtime and runtime.status == "Running"
            ),
            "daily_operating_hours": round(
                sum(daily_usage.values()) / 3600.0, 3
            ),
            "weekly_operating_hours": round(
                sum(weekly_usage.values()) / 3600.0, 3
            ),
            "monthly_operating_hours": round(
                sum(monthly_usage.values()) / 3600.0, 3
            ),
            "lifetime_operating_hours": round(
                lifetime_total, 3
            ),
        },
        "equipment": equipment_items,
    }


# ---------------------------------------------------------
# Daily Usage
# ---------------------------------------------------------

@router.get("/api/usage/equipment/daily")
def get_daily_equipment_usage(
    reference_date: date | None = Query(default=None),
    db: Session = Depends(_get_db),
):

    selected_date = (
        reference_date or _get_reporting_date(db)
    )

    return _build_period_response(
        db, "daily", selected_date
    )


# ---------------------------------------------------------
# Weekly Usage
# ---------------------------------------------------------

@router.get("/api/usage/equipment/weekly")
def get_weekly_equipment_usage(
    reference_date: date | None = Query(default=None),
    db: Session = Depends(_get_db),
):

    selected_date = (
        reference_date or _get_reporting_date(db)
    )

    return _build_period_response(
        db, "weekly", selected_date
    )


# ---------------------------------------------------------
# Monthly Usage
# ---------------------------------------------------------

@router.get("/api/usage/equipment/monthly")
def get_monthly_equipment_usage(
    reference_date: date | None = Query(default=None),
    db: Session = Depends(_get_db),
):

    selected_date = (
        reference_date or _get_reporting_date(db)
    )

    return _build_period_response(
        db, "monthly", selected_date
    )


# ---------------------------------------------------------
# Individual Equipment Usage
# ---------------------------------------------------------

@router.get("/api/usage/equipment/{equipment_id}")
def get_individual_equipment_usage(
    equipment_id: str,
    db: Session = Depends(_get_db),
):

    asset = (
        db.query(Equipment)
        .filter(
            Equipment.equipment_id == equipment_id
        )
        .first()
    )

    if asset is None:
        raise HTTPException(
            status_code=404,
            detail="Equipment was not found.",
        )

    runtime = (
        db.query(EquipmentRuntime)
        .filter(
            EquipmentRuntime.equipment_id == equipment_id
        )
        .first()
    )

    schedule = (
        db.query(MaintenanceSchedule)
        .filter(
            MaintenanceSchedule.equipment_id == equipment_id
        )
        .first()
    )

    reporting_date = _get_reporting_date(db)

    periods = {}

    for period in ("daily", "weekly", "monthly"):

        start_date, end_date = _get_period_range(
            period, reporting_date
        )

        usage_map = _get_usage_by_equipment(
            db, start_date, end_date
        )

        periods[period] = round(
            usage_map.get(equipment_id, 0.0) / 3600.0,
            3,
        )

    lifetime_seconds = (
        float(runtime.total_operating_seconds or 0)
        if runtime else 0.0
    )

    maintenance = None

    if schedule:
        maintenance = {
            "interval_value": schedule.interval_value,
            "interval_unit": schedule.interval_unit,
            "current_usage": schedule.current_usage,
            "last_service_date": (
                schedule.last_service_date.isoformat()
                if schedule.last_service_date
                else None
            ),
            "next_service_date": (
                schedule.next_service_date.isoformat()
                if schedule.next_service_date
                else None
            ),
        }

    return {
        "equipment_id": asset.equipment_id,
        "equipment_name": asset.name,
        "location": asset.location,
        "equipment_status": asset.status,
        "reporting_date": reporting_date.isoformat(),
        "simulation_mode": (
            "SIMULATED — not physical sensor telemetry"
        ),
        "operating_hours": {
            "daily": periods["daily"],
            "weekly": periods["weekly"],
            "monthly": periods["monthly"],
            "lifetime": round(
                lifetime_seconds / 3600.0, 3
            ),
        },
        "maintenance": maintenance,
        "runtime_status": (
            runtime.status if runtime
            else "Not configured"
        ),
    }
