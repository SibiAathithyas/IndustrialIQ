from datetime import date, datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from src.auth import get_current_user
from src.database import SessionLocal
from src.models import Equipment, MaintenanceHistory, MaintenanceSchedule, Notification, User

router = APIRouter(prefix="/api/notifications", tags=["Notifications"])
THRESHOLDS = ((80, "Upcoming", "Upcoming maintenance"), (95, "Urgent", "Urgent maintenance"), (100, "Due", "Maintenance due"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _user_id(user):
    value = getattr(user, "id", None)
    if value is None and isinstance(user, dict):
        value = user.get("id")
    if value is None:
        raise HTTPException(status_code=401, detail="Authenticated user ID is unavailable.")
    return int(value)


def _progress(schedule, today):
    if not schedule or not schedule.interval_value or schedule.interval_value <= 0:
        return 0.0
    if schedule.interval_unit == "days":
        start = schedule.last_service_date or (schedule.created_at.date() if schedule.created_at else today)
        return max(0.0, ((today - start).days / float(schedule.interval_value)) * 100.0)
    return max(0.0, (float(schedule.current_usage or 0) / float(schedule.interval_value)) * 100.0)


def _cycle_key(db, equipment_id):
    event = (db.query(MaintenanceHistory)
        .filter(MaintenanceHistory.equipment_id == equipment_id,
                MaintenanceHistory.status == "Completed",
                MaintenanceHistory.event_type == "preventive_service")
        .order_by(MaintenanceHistory.created_at.desc(), MaintenanceHistory.id.desc())
        .first())
    return f"service-{event.id}" if event else "initial"


def _generate_notifications(db):
    users = db.query(User).filter(User.is_active == 1).all()
    if not users:
        return
    schedules = db.query(MaintenanceSchedule).all()
    today = date.today()
    for schedule in schedules:
        equipment = db.query(Equipment).filter(Equipment.equipment_id == schedule.equipment_id).first()
        if not equipment:
            continue
        progress = _progress(schedule, today)
        cycle = _cycle_key(db, schedule.equipment_id)
        for threshold, level, label in THRESHOLDS:
            if progress < threshold:
                continue
            for user in users:
                exists = db.query(Notification.id).filter(
                    Notification.user_id == user.id,
                    Notification.equipment_id == schedule.equipment_id,
                    Notification.maintenance_cycle == cycle,
                    Notification.threshold == threshold,
                ).first()
                if exists:
                    continue
                title = f"{label}: {equipment.name}"
                message = (f"{equipment.equipment_id} has consumed {progress:.1f}% of its "
                           f"{schedule.interval_value:g} {schedule.interval_unit.replace('_', ' ')} maintenance interval. "
                           f"Threshold reached: {threshold}%." )
                db.add(Notification(
                    user_id=user.id, equipment_id=schedule.equipment_id, maintenance_cycle=cycle,
                    threshold=threshold, alert_level=level, title=title, message=message,
                ))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()


def _payload(item):
    return {
        "id": item.id, "equipment_id": item.equipment_id, "maintenance_cycle": item.maintenance_cycle,
        "threshold": item.threshold, "alert_level": item.alert_level, "title": item.title,
        "message": item.message, "is_read": bool(item.is_read), "is_archived": bool(item.is_archived),
        "created_at": item.created_at.isoformat() if item.created_at else None,
    }


@router.get("")
def list_notifications(view: str = "all", limit: int = 100, user=Depends(get_current_user), db: Session = Depends(get_db)):
    if limit < 1 or limit > 500:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 500")
    _generate_notifications(db)
    query = db.query(Notification).filter(Notification.user_id == _user_id(user))
    if view == "following":
        query = query.filter(Notification.is_archived == 0, Notification.is_read == 0)
    elif view == "archive":
        query = query.filter(Notification.is_archived == 1)
    elif view == "all":
        query = query.filter(Notification.is_archived == 0)
    else:
        raise HTTPException(status_code=422, detail="view must be all, following, or archive")
    items = query.order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    unread = db.query(Notification).filter(Notification.user_id == _user_id(user), Notification.is_read == 0, Notification.is_archived == 0).count()
    return {"notifications": [_payload(item) for item in items], "unread_count": unread}


@router.patch("/{notification_id}/read")
def mark_notification_read(notification_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == _user_id(user)).first()
    if not item:
        raise HTTPException(status_code=404, detail="Notification not found")
    item.is_read = 1
    db.commit()
    return {"message": "Notification marked as read", "notification": _payload(item)}


@router.post("/read-all")
def mark_all_read(user=Depends(get_current_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(Notification.user_id == _user_id(user), Notification.is_archived == 0, Notification.is_read == 0).update({"is_read": 1}, synchronize_session=False)
    db.commit()
    return {"message": "All notifications marked as read"}


@router.patch("/{notification_id}/archive")
def archive_notification(notification_id: int, user=Depends(get_current_user), db: Session = Depends(get_db)):
    item = db.query(Notification).filter(Notification.id == notification_id, Notification.user_id == _user_id(user)).first()
    if not item:
        raise HTTPException(status_code=404, detail="Notification not found")
    item.is_archived = 1
    item.is_read = 1
    db.commit()
    return {"message": "Notification archived"}
