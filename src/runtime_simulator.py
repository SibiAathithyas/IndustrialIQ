"""Persistent accelerated operating-hour simulator for IndustrialIQ.

Demonstration mode: 1 real minute = 1 simulated operating hour.

Operating windows are the first N hours of each configured simulated day.
The simulator clock advances continuously, but operating hours, maintenance
hour meters, and usage logs advance only inside configured operating windows.
Cycle-based maintenance schedules are retained but are incremented only by
explicit cycle events; elapsed time is never misrepresented as cycles.
"""

import asyncio
from datetime import datetime, timezone, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from src.database import SessionLocal
from src.models import (
    Equipment,
    EquipmentOperatingConfig,
    EquipmentRuntime,
    EquipmentRuntimeLog,
    MaintenanceSchedule,
)

router = APIRouter(tags=["Equipment Runtime Simulator"])

SIMULATED_SECONDS_PER_REAL_SECOND = 60.0
TICK_SECONDS = 1.0
DAY_SECONDS = 24.0 * 60.0 * 60.0

WEEKDAY_NAMES = [
    "Monday", "Tuesday", "Wednesday", "Thursday",
    "Friday", "Saturday", "Sunday",
]


def utc_now():
    return datetime.now(timezone.utc)


def as_utc(value):
    """Normalize SQLite naive datetimes to UTC-aware datetimes."""
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _daily_limit_seconds(config):
    hours = float(config.daily_operating_hours or 0)
    return max(0.0, min(24.0, hours)) * 3600.0


def _weekday_for_day(day_index, anchor_weekday):
    return WEEKDAY_NAMES[(int(anchor_weekday) + int(day_index)) % 7]


def _is_operating_at(elapsed_seconds, anchor_weekday, config):
    """Return whether a simulated elapsed timestamp is inside its shift."""
    allowed_days = set(config.operating_days or [])
    daily_limit = _daily_limit_seconds(config)
    if not allowed_days or daily_limit <= 0:
        return False

    day_index = int(max(0.0, elapsed_seconds) // DAY_SECONDS)
    second_in_day = max(0.0, elapsed_seconds) - day_index * DAY_SECONDS
    weekday = _weekday_for_day(day_index, anchor_weekday)
    return weekday in allowed_days and second_in_day < daily_limit


def _operating_seconds_between(start_seconds, end_seconds, anchor_weekday, config):
    """Calculate seconds overlapping configured daily operating windows."""
    if end_seconds <= start_seconds:
        return 0.0

    allowed_days = set(config.operating_days or [])
    daily_limit = _daily_limit_seconds(config)
    if not allowed_days or daily_limit <= 0:
        return 0.0

    total = 0.0
    cursor = max(0.0, float(start_seconds))
    end_seconds = max(cursor, float(end_seconds))

    while cursor < end_seconds:
        day_index = int(cursor // DAY_SECONDS)
        day_start = day_index * DAY_SECONDS
        day_end = day_start + DAY_SECONDS
        segment_end = min(end_seconds, day_end)

        weekday = _weekday_for_day(day_index, anchor_weekday)
        if weekday in allowed_days:
            window_end = day_start + daily_limit
            overlap_start = max(cursor, day_start)
            overlap_end = min(segment_end, window_end)
            if overlap_end > overlap_start:
                total += overlap_end - overlap_start

        # Defensive guard against malformed floating-point boundaries.
        if segment_end <= cursor:
            break
        cursor = segment_end

    return total


def initialize_runtime_records():
    """Initialize eligible equipment while preserving existing totals."""
    db = SessionLocal()
    now = utc_now()
    try:
        rows = (
            db.query(Equipment, EquipmentOperatingConfig)
            .join(
                EquipmentOperatingConfig,
                EquipmentOperatingConfig.equipment_id == Equipment.equipment_id,
            )
            .filter(Equipment.status.notin_(["Retired", "Offline"]))
            .all()
        )

        for asset, config in rows:
            runtime = (
                db.query(EquipmentRuntime)
                .filter(EquipmentRuntime.equipment_id == asset.equipment_id)
                .first()
            )

            if runtime is None:
                runtime = EquipmentRuntime(
                    equipment_id=asset.equipment_id,
                    status="Running",
                    simulation_started_at=now,
                    last_tick_at=now,
                    simulated_elapsed_seconds=0.0,
                    total_operating_seconds=0.0,
                    anchor_weekday=now.weekday(),
                )
                db.add(runtime)
            else:
                # Exclude server downtime; retain all previously accumulated data.
                runtime.last_tick_at = now
                runtime.status = "Running"

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _tick_once():
    """Advance simulated time and persist only scheduled operating time."""
    db = SessionLocal()
    now = utc_now()
    try:
        rows = (
            db.query(
                EquipmentRuntime,
                Equipment,
                EquipmentOperatingConfig,
                MaintenanceSchedule,
            )
            .join(
                Equipment,
                Equipment.equipment_id == EquipmentRuntime.equipment_id,
            )
            .join(
                EquipmentOperatingConfig,
                EquipmentOperatingConfig.equipment_id == Equipment.equipment_id,
            )
            .outerjoin(
                MaintenanceSchedule,
                MaintenanceSchedule.equipment_id == Equipment.equipment_id,
            )
            .filter(EquipmentRuntime.status == "Running")
            .filter(Equipment.status.notin_(["Retired", "Offline"]))
            .all()
        )

        for runtime, asset, config, schedule in rows:
            previous_tick = as_utc(runtime.last_tick_at or now)
            real_elapsed = max(0.0, (now - previous_tick).total_seconds())
            if real_elapsed <= 0:
                continue

            simulated_delta = real_elapsed * SIMULATED_SECONDS_PER_REAL_SECOND
            old_simulated = float(runtime.simulated_elapsed_seconds or 0.0)
            new_simulated = old_simulated + simulated_delta

            operating_delta = _operating_seconds_between(
                old_simulated,
                new_simulated,
                runtime.anchor_weekday,
                config,
            )

            runtime.simulated_elapsed_seconds = new_simulated
            runtime.total_operating_seconds = (
                float(runtime.total_operating_seconds or 0.0) + operating_delta
            )
            runtime.last_tick_at = now

            if operating_delta > 0:
                operating_hours = operating_delta / 3600.0

                # Only hour-based schedules consume operating-hour meter units.
                # Cycle schedules are updated by explicit cycle events instead.
                if schedule is not None and schedule.interval_unit == "operating_hours":
                    schedule.current_usage = (
                        float(schedule.current_usage or 0.0) + operating_hours
                    )

                simulated_timestamp = (
                    as_utc(runtime.simulation_started_at)
                    + timedelta(seconds=new_simulated)
                )
                db.add(EquipmentRuntimeLog(
                    equipment_id=asset.equipment_id,
                    operating_seconds=operating_delta,
                    simulated_at=simulated_timestamp,
                ))

        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


async def runtime_worker():
    """Background worker: 1 real second = 60 simulated seconds."""
    while True:
        try:
            await asyncio.to_thread(_tick_once)
        except Exception as exc:
            print(f"[IndustrialIQ Runtime Simulator] Tick failed: {exc}")
        await asyncio.sleep(TICK_SECONDS)


def runtime_status_payload(db: Session, equipment_id: str):
    """Return runtime, schedule, and current operating-window information."""
    asset = (
        db.query(Equipment)
        .filter(Equipment.equipment_id == equipment_id)
        .first()
    )
    if asset is None:
        raise HTTPException(status_code=404, detail="Equipment was not found.")

    runtime = (
        db.query(EquipmentRuntime)
        .filter(EquipmentRuntime.equipment_id == equipment_id)
        .first()
    )
    config = (
        db.query(EquipmentOperatingConfig)
        .filter(EquipmentOperatingConfig.equipment_id == equipment_id)
        .first()
    )
    schedule = (
        db.query(MaintenanceSchedule)
        .filter(MaintenanceSchedule.equipment_id == equipment_id)
        .first()
    )

    if runtime is None or config is None:
        return {
            "equipment_id": equipment_id,
            "runtime_configured": False,
            "status": "Not configured",
            "message": "Runtime simulation requires an operating configuration.",
        }

    elapsed = float(runtime.simulated_elapsed_seconds or 0.0)
    eligible_status = asset.status not in ("Retired", "Offline")
    currently_operating = (
        runtime.status == "Running"
        and eligible_status
        and _is_operating_at(elapsed, runtime.anchor_weekday, config)
    )
    if not eligible_status or runtime.status != "Running":
        display_status = "Stopped"
    elif currently_operating:
        display_status = "Running"
    else:
        display_status = "Scheduled Downtime"

    daily_limit = _daily_limit_seconds(config) / 3600.0
    day_index = int(max(0.0, elapsed) // DAY_SECONDS)
    second_in_day = max(0.0, elapsed) - day_index * DAY_SECONDS
    weekday_today = _weekday_for_day(day_index, runtime.anchor_weekday)
    allowed_days = set(config.operating_days or [])
    if weekday_today in allowed_days and second_in_day < _daily_limit_seconds(config):
        seconds_until_next_shift = 0.0
    else:
        seconds_until_next_shift = max(0.0, DAY_SECONDS - second_in_day)

    return {
        "equipment_id": equipment_id,
        "runtime_configured": True,
        "status": display_status,
        "simulator_status": runtime.status,
        "currently_operating": currently_operating,
        "simulation_mode": "SIMULATED — not physical sensor telemetry",
        "speed": "1 real minute = 1 simulated operating hour",
        "operating_frequency": config.operating_frequency,
        "daily_operating_hours": config.daily_operating_hours,
        "operating_days": config.operating_days or [],
        "simulated_elapsed_hours": round(elapsed / 3600.0, 3),
        "lifetime_simulated_operating_hours": round(
            float(runtime.total_operating_seconds or 0.0) / 3600.0, 3
        ),
        "maintenance_meter_unit": schedule.interval_unit if schedule else None,
        "maintenance_cycle_usage": (
            round(float(schedule.current_usage or 0.0), 3) if schedule else None
        ),
        "maintenance_interval": float(schedule.interval_value) if schedule else None,
        "maintenance_cycle_usage_hours": (
            round(float(schedule.current_usage or 0.0), 3)
            if schedule and schedule.interval_unit == "operating_hours"
            else None
        ),
        "maintenance_interval_hours": (
            float(schedule.interval_value)
            if schedule and schedule.interval_unit == "operating_hours"
            else None
        ),
        "simulated_weekday": weekday_today,
        "simulated_hour_of_day": round(second_in_day / 3600.0, 3),
        "daily_operating_limit_hours": round(daily_limit, 3),
        "seconds_until_next_shift": round(seconds_until_next_shift, 2),
        "last_tick_at": as_utc(runtime.last_tick_at).isoformat() if runtime.last_tick_at else None,
    }


def _get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@router.get("/api/equipment/{equipment_id}/runtime")
def get_equipment_runtime(equipment_id: str, db: Session = Depends(_get_db)):
    return runtime_status_payload(db, equipment_id)


@router.get("/api/runtime/overview")
def get_runtime_overview(db: Session = Depends(_get_db)):
    assets = (
        db.query(Equipment)
        .filter(Equipment.status.notin_(["Retired", "Offline"]))
        .all()
    )
    items = [runtime_status_payload(db, asset.equipment_id) for asset in assets]
    return {
        "mode": "SIMULATED — not physical sensor telemetry",
        "speed": "1 real minute = 1 simulated operating hour",
        "summary": {
            "total": len(items),
            "running": sum(1 for item in items if item.get("status") == "Running"),
            "scheduled_downtime": sum(
                1 for item in items if item.get("status") == "Scheduled Downtime"
            ),
            "not_configured": sum(
                1 for item in items if not item.get("runtime_configured")
            ),
        },
        "equipment": items,
    }
