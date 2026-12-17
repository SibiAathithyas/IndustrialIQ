from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from src.database import SessionLocal
from src.models import SensorDataUsage


router = APIRouter(tags=["Equipment Usage"])


# ---------------------------------------------------------
# Database dependency
# ---------------------------------------------------------

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------
# Utility functions
# ---------------------------------------------------------

def utc_now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def bytes_to_kb(value):
    return round(value / 1024, 2)


def bytes_to_mb(value):
    return round(value / (1024 * 1024), 2)


def bytes_to_gb(value):
    return round(value / (1024 * 1024 * 1024), 4)


def get_month_start(value):
    return value.replace(
        day=1, hour=0, minute=0, second=0, microsecond=0
    )


def get_previous_month(value):
    current_month = get_month_start(value)
    previous_month_last_day = current_month - timedelta(days=1)
    return get_month_start(previous_month_last_day)


# ---------------------------------------------------------
# Record usage
# ---------------------------------------------------------

def record_sensor_usage(
    *,
    equipment_id=None,
    source,
    payload_bytes,
    reading_count=1,
):
    if payload_bytes < 0:
        raise ValueError("payload_bytes cannot be negative.")

    if reading_count < 0:
        raise ValueError("reading_count cannot be negative.")

    db = SessionLocal()

    try:
        record = SensorDataUsage(
            equipment_id=equipment_id,
            source=source,
            payload_bytes=payload_bytes,
            reading_count=reading_count,
            recorded_at=utc_now(),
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
# Equipment usage overview
# ---------------------------------------------------------

@router.get(
    "/api/usage/sensor-data/overview",
    summary="Get Equipment Usage Overview",
    description="Return daily, weekly, monthly and lifetime usage statistics.",
)
def get_sensor_usage_overview(db: Session = Depends(get_db)):

    now = utc_now()

    today_start = now.replace(
        hour=0,
        minute=0,
        second=0,
        microsecond=0,
    )

    week_start = today_start - timedelta(days=today_start.weekday())
    month_start = get_month_start(now)

    trend_start = get_month_start(now - timedelta(days=365))

    records = (
        db.query(SensorDataUsage)
        .filter(SensorDataUsage.recorded_at >= trend_start)
        .order_by(SensorDataUsage.recorded_at.asc())
        .all()
    )

    lifetime_bytes = (
        db.query(func.coalesce(func.sum(SensorDataUsage.payload_bytes), 0))
        .scalar()
    )

    lifetime_readings = (
        db.query(func.coalesce(func.sum(SensorDataUsage.reading_count), 0))
        .scalar()
    )

    today_bytes = 0
    week_bytes = 0
    month_bytes = 0

    today_readings = 0
    week_readings = 0
    month_readings = 0

    daily_totals = {}
    monthly_totals = {}

    for record in records:
        recorded_at = record.recorded_at

        if recorded_at is None:
            continue

        payload_size = int(record.payload_bytes or 0)
        readings = int(record.reading_count or 0)
        record_date = recorded_at.date()

        daily_totals[record_date] = daily_totals.get(record_date, 0) + payload_size
        month_key = recorded_at.strftime("%Y-%m")
        monthly_totals[month_key] = monthly_totals.get(month_key, 0) + payload_size

        if recorded_at >= today_start:
            today_bytes += payload_size
            today_readings += readings

        if recorded_at >= week_start:
            week_bytes += payload_size
            week_readings += readings

        if recorded_at >= month_start:
            month_bytes += payload_size
            month_readings += readings

    daily_trend = []
    for day_offset in range(29, -1, -1):
        current_date = today_start.date() - timedelta(days=day_offset)
        usage_bytes = daily_totals.get(current_date, 0)
        daily_trend.append({
            "date": current_date.isoformat(),
            "usage_bytes": usage_bytes,
            "usage_kb": bytes_to_kb(usage_bytes),
            "usage_mb": bytes_to_mb(usage_bytes),
        })

    monthly_trend = []
    current_month = get_month_start(now)
    for month_offset in range(11, -1, -1):
        month_date = current_month
        for _ in range(month_offset):
            month_date = get_previous_month(month_date)

        month_key = month_date.strftime("%Y-%m")
        usage_bytes = monthly_totals.get(month_key, 0)
        monthly_trend.append({
            "month": month_key,
            "usage_bytes": usage_bytes,
            "usage_mb": bytes_to_mb(usage_bytes),
            "usage_gb": bytes_to_gb(usage_bytes),
        })

    lifetime_bytes_value = int(lifetime_bytes or 0)
    lifetime_readings_value = int(lifetime_readings or 0)

    return {
        "data_source": "sqlite",
        "measurement": "Incoming prediction API payload size",
        "unit": "bytes",
        "summary": {
            "today": {
                "usage_bytes": today_bytes,
                "usage_kb": bytes_to_kb(today_bytes),
                "usage_mb": bytes_to_mb(today_bytes),
                "readings": today_readings,
            },
            "this_week": {
                "usage_bytes": week_bytes,
                "usage_kb": bytes_to_kb(week_bytes),
                "usage_mb": bytes_to_mb(week_bytes),
                "readings": week_readings,
            },
            "this_month": {
                "usage_bytes": month_bytes,
                "usage_kb": bytes_to_kb(month_bytes),
                "usage_mb": bytes_to_mb(month_bytes),
                "readings": month_readings,
            },
            "lifetime": {
                "usage_bytes": lifetime_bytes_value,
                "usage_kb": bytes_to_kb(lifetime_bytes_value),
                "usage_mb": bytes_to_mb(lifetime_bytes_value),
                "usage_gb": bytes_to_gb(lifetime_bytes_value),
                "readings": lifetime_readings_value,
            },
        },
        "daily_trend": daily_trend,
        "monthly_trend": monthly_trend,
        "generated_at": now.isoformat(),
    }
