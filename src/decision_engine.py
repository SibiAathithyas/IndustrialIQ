"""Rule-based maintenance decision layer for IndustrialIQ.

This module interprets equipment registry values and the latest predictions
explicitly linked to each equipment_id. It does not treat unrelated prediction
history as evidence for an asset, and it keeps failure probability and RUL
as separate signals.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from src.models import Equipment, PredictionHistory


SEVERITY = {"Healthy": 0, "Low": 0, "Watch": 1, "Medium": 1,
            "High": 2, "Critical": 3, "Offline": 3}


def _normalise(value: Any) -> str:
    return str(value or "").strip().lower()


def _risk_from_health(health_score: float) -> tuple[str, str]:
    """Return an urgency label and explanation from the registry health score."""
    if health_score <= 50:
        return "Critical", f"Health score is {health_score:.0f}%, at or below the 50% critical threshold."
    if health_score <= 70:
        return "High", f"Health score is {health_score:.0f}%, at or below the 70% high-priority threshold."
    if health_score <= 85:
        return "Watch", f"Health score is {health_score:.0f}%, at or below the 85% watch threshold."
    return "Low", f"Health score is {health_score:.0f}%, above the 85% watch threshold."


def _prediction_evidence(record: PredictionHistory | None) -> list[dict[str, Any]]:
    """Interpret one latest asset-linked prediction without mixing model scales."""
    if record is None:
        return []

    evidence: list[dict[str, Any]] = []
    model_type = _normalise(record.model_type)

    if model_type == "failure":
        probability = record.failure_probability
        if probability is not None:
            probability = float(probability)
            if probability >= 0.70:
                urgency, detail = "Critical", f"Failure model estimates {probability:.1%} failure probability."
            elif probability >= 0.40:
                urgency, detail = "High", f"Failure model estimates {probability:.1%} failure probability."
            elif probability >= 0.20:
                urgency, detail = "Watch", f"Failure model estimates {probability:.1%} failure probability."
            else:
                urgency, detail = "Low", f"Failure model estimates {probability:.1%} failure probability."
            evidence.append({"signal": "failure_probability", "urgency": urgency,
                             "detail": detail, "value": probability,
                             "model_name": record.model_name,
                             "prediction_id": record.id})
        elif record.risk_level:
            label = str(record.risk_level).strip().title()
            if label in SEVERITY:
                evidence.append({"signal": "failure_model_risk", "urgency": label,
                                 "detail": f"Failure model recorded risk level: {label}.",
                                 "model_name": record.model_name,
                                 "prediction_id": record.id})

    elif model_type == "rul":
        # NASA RUL is expressed in model cycles, not hours, days, or kilometres.
        value = None
        text = str(record.prediction or "")
        try:
            value = float(text.lower().replace("cycles", "").strip())
        except (TypeError, ValueError):
            value = None
        if value is not None:
            if value <= 10:
                urgency = "Critical"
            elif value <= 25:
                urgency = "High"
            elif value <= 50:
                urgency = "Watch"
            else:
                urgency = "Low"
            evidence.append({"signal": "predicted_rul_cycles", "urgency": urgency,
                             "detail": f"NASA model estimates {value:.1f} remaining cycles (model-specific unit).",
                             "value": value, "unit": "cycles",
                             "model_name": record.model_name,
                             "prediction_id": record.id})

    return evidence


def _recommendation(urgency: str, status: str, reasons: list[str]) -> tuple[str, str]:
    status_key = _normalise(status)
    if status_key == "offline" or urgency == "Critical":
        return ("Inspect immediately", "Arrange an immediate inspection. Follow site safety and isolation procedures before intervention.")
    if urgency == "High":
        return ("Schedule priority maintenance", "Schedule a technician inspection at the next available maintenance window.")
    if urgency == "Watch":
        return ("Increase monitoring", "Review operating conditions and schedule a follow-up inspection.")
    return ("Continue routine monitoring", "No elevated maintenance signal was identified. Continue the normal inspection schedule.")


def build_maintenance_overview(db: Session) -> dict[str, Any]:
    """Build a prioritised, explainable maintenance view from existing DB rows."""
    equipment_rows = db.query(Equipment).all()
    prediction_rows = (
        db.query(PredictionHistory)
        .filter(PredictionHistory.equipment_id.isnot(None))
        .order_by(PredictionHistory.created_at.desc(), PredictionHistory.id.desc())
        .all()
    )

    # Keep the latest record per (equipment, model type), not just one model total.
    latest_by_asset_model: dict[tuple[str, str], PredictionHistory] = {}
    for record in prediction_rows:
        key = (str(record.equipment_id), _normalise(record.model_type))
        latest_by_asset_model.setdefault(key, record)

    queue: list[dict[str, Any]] = []
    for asset in equipment_rows:
        health_urgency, health_reason = _risk_from_health(float(asset.health_score))
        reasons = [health_reason]
        evidence: list[dict[str, Any]] = []

        for model_type in ("failure", "rul"):
            latest = latest_by_asset_model.get((asset.equipment_id, model_type))
            evidence.extend(_prediction_evidence(latest))

        urgency_candidates = [health_urgency]
        urgency_candidates.extend(item["urgency"] for item in evidence)
        if _normalise(asset.status) == "offline":
            urgency_candidates.append("Offline")
            reasons.append("Equipment registry status is Offline.")

        urgency = max(urgency_candidates, key=lambda item: SEVERITY.get(item, 0))
        reasons.extend(item["detail"] for item in evidence)
        action, recommendation = _recommendation(urgency, asset.status, reasons)

        # A transparent ordinal score, not a probability or model confidence.
        priority_score = {"Low": 10, "Watch": 40, "High": 70, "Critical": 90, "Offline": 100}.get(urgency, 10)
        queue.append({
            "equipment_id": asset.equipment_id,
            "name": asset.name,
            "location": asset.location,
            "temperature": asset.temperature,
            "vibration": asset.vibration,
            "health_score": asset.health_score,
            "status": asset.status,
            "registered_risk_level": asset.risk_level,
            "maintenance_urgency": urgency,
            "priority_score": priority_score,
            "recommended_action": action,
            "recommendation": recommendation,
            "reasons": reasons,
            "prediction_evidence": evidence,
            "latest_prediction_at": max(
                (item.created_at for item in [
                    latest_by_asset_model.get((asset.equipment_id, "failure")),
                    latest_by_asset_model.get((asset.equipment_id, "rul")),
                ] if item is not None and item.created_at is not None),
                default=None,
            ).isoformat() if any(
                latest_by_asset_model.get((asset.equipment_id, kind)) is not None
                for kind in ("failure", "rul")
            ) else None,
            "data_note": "Illustrative equipment registry values; not live telemetry.",
        })

    queue.sort(key=lambda item: (-item["priority_score"], item["health_score"], item["name"]))
    counts = {"critical": 0, "high": 0, "watch": 0, "low": 0}
    for item in queue:
        key = item["maintenance_urgency"].lower()
        if key in counts:
            counts[key] += 1

    alerts = [
        {
            "equipment_id": item["equipment_id"],
            "equipment_name": item["name"],
            "location": item["location"],
            "severity": item["maintenance_urgency"],
            "title": f"{item['maintenance_urgency']} maintenance attention: {item['name']}",
            "message": item["reasons"][0],
            "recommended_action": item["recommended_action"],
        }
        for item in queue if item["maintenance_urgency"] in ("Critical", "High")
    ]

    return {
        "data_source": "sqlite_registry_and_linked_prediction_history",
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "summary": {
            "total_equipment": len(queue),
            "critical": counts["critical"],
            "high": counts["high"],
            "watch": counts["watch"],
            "low": counts["low"],
            "alerts": len(alerts),
            "linked_prediction_records_used": sum(
                1 for item in queue for _ in item["prediction_evidence"]
            ),
        },
        "maintenance_queue": queue,
        "alerts": alerts,
        "methodology": {
            "health_score_thresholds": "<=50 Critical; <=70 High; <=85 Watch; >85 Low",
            "failure_probability_thresholds": ">=70% Critical; >=40% High; >=20% Watch; otherwise Low",
            "rul_thresholds": "<=10 cycles Critical; <=25 High; <=50 Watch; >50 Low",
            "rul_unit_note": "RUL values are model cycles, not hours, days, or kilometres.",
            "association_rule": "Only prediction records with a matching equipment_id are used. Unlinked records are excluded.",
            "score_note": "priority_score is an ordinal rule-based ranking, not a probability or validated failure score.",
        },
    }
