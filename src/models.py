from sqlalchemy import (
    Column, Integer, String, Float, JSON, DateTime, Date, ForeignKey, Text, UniqueConstraint
)
from sqlalchemy.sql import func

from src.database import Base


class Equipment(Base):
    __tablename__ = "equipment"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, unique=True, nullable=False, index=True)
    name = Column(String, nullable=False)
    location = Column(String, nullable=False)
    temperature = Column(Float, nullable=False)
    vibration = Column(Float, nullable=False)
    health_score = Column(Integer, nullable=False)
    status = Column(String, nullable=False)
    risk_level = Column(String, nullable=False)


class PredictionHistory(Base):
    __tablename__ = "prediction_history"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, nullable=True, index=True)
    model_type = Column(String, nullable=False, index=True)
    model_name = Column(String, nullable=False)
    input_data = Column(JSON, nullable=False)
    prediction = Column(String, nullable=False)
    failure_probability = Column(Float, nullable=True)
    predicted_class = Column(Integer, nullable=True)
    risk_level = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MaintenanceSchedule(Base):
    __tablename__ = "maintenance_schedules"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    interval_value = Column(Float, nullable=False)
    interval_unit = Column(String, nullable=False)
    current_usage = Column(Float, nullable=False, default=0)
    last_service_date = Column(Date, nullable=True)
    next_service_date = Column(Date, nullable=True)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), nullable=True)


class MaintenanceHistory(Base):
    __tablename__ = "maintenance_history"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), nullable=False, index=True)
    event_date = Column(Date, nullable=False)
    event_type = Column(String, nullable=False)
    description = Column(Text, nullable=False)
    performed_by = Column(String, nullable=True)
    status = Column(String, nullable=False, default="Completed")
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EquipmentOperatingConfig(Base):
    __tablename__ = "equipment_operating_configs"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    operating_frequency = Column(String, nullable=False, default="Daily")
    daily_operating_hours = Column(Float, nullable=False, default=8.0)
    operating_days = Column(JSON, nullable=False)
    warning_thresholds = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EquipmentRuntime(Base):
    __tablename__ = "equipment_runtime"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), unique=True, nullable=False, index=True)
    status = Column(String, nullable=False, default="Running")
    simulation_started_at = Column(DateTime(timezone=True), nullable=False)
    last_tick_at = Column(DateTime(timezone=True), nullable=False)
    simulated_elapsed_seconds = Column(Float, nullable=False, default=0.0)
    total_operating_seconds = Column(Float, nullable=False, default=0.0)
    anchor_weekday = Column(Integer, nullable=False, default=0)
    total_completed_cycles = Column(Integer, nullable=False, default=0)


class EquipmentCycleLog(Base):
    __tablename__ = "equipment_cycle_logs"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), nullable=False, index=True)
    cycles_completed = Column(Integer, nullable=False)
    source = Column(String(100), nullable=True)
    notes = Column(Text, nullable=True)
    event_at = Column(DateTime(timezone=True), nullable=False, index=True)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(100), nullable=False)
    email = Column(String(255), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    role = Column(String(30), nullable=False, default="Operator")
    is_active = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SensorDataUsage(Base):
    __tablename__ = "sensor_data_usage"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, nullable=True, index=True)
    source = Column(String(50), nullable=False, index=True)
    payload_bytes = Column(Integer, nullable=False)
    reading_count = Column(Integer, nullable=False, default=1)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class EquipmentRuntimeLog(Base):
    __tablename__ = "equipment_runtime_logs"
    id = Column(Integer, primary_key=True, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), nullable=False, index=True)
    operating_seconds = Column(Float, nullable=False)
    simulated_at = Column(DateTime(timezone=True), nullable=False, index=True)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (UniqueConstraint("user_id", "equipment_id", "maintenance_cycle", "threshold", name="uq_notification_cycle_threshold_user"),)

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    equipment_id = Column(String, ForeignKey("equipment.equipment_id", ondelete="CASCADE"), nullable=False, index=True)
    maintenance_cycle = Column(String(80), nullable=False)
    threshold = Column(Integer, nullable=False)
    alert_level = Column(String(20), nullable=False)
    title = Column(String(200), nullable=False)
    message = Column(Text, nullable=False)
    is_read = Column(Integer, nullable=False, default=0, index=True)
    is_archived = Column(Integer, nullable=False, default=0, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
