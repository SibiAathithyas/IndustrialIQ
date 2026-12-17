
from src.database import SessionLocal
from src.models import Equipment

equipment_data = [
    {
        "equipment_id": "P-004",
        "name": "Pump P-04",
        "location": "Line 2",
        "temperature": 78.4,
        "vibration": 6.2,
        "health_score": 74,
        "status": "Needs Attention",
        "risk_level": "High",
    },
    {
        "equipment_id": "M-012",
        "name": "Motor M-12",
        "location": "Line 1",
        "temperature": 69.1,
        "vibration": 4.8,
        "health_score": 82,
        "status": "Needs Attention",
        "risk_level": "Watch",
    },
    {
        "equipment_id": "C-002",
        "name": "Compressor C-02",
        "location": "Line 3",
        "temperature": 54.6,
        "vibration": 2.1,
        "health_score": 96,
        "status": "Healthy",
        "risk_level": "Low",
    },
    {
        "equipment_id": "F-007",
        "name": "Fan F-07",
        "location": "Line 4",
        "temperature": 61.2,
        "vibration": 2.7,
        "health_score": 91,
        "status": "Healthy",
        "risk_level": "Low",
    },
]

db = SessionLocal()

try:
    for item in equipment_data:
        existing = db.query(Equipment).filter_by(
            equipment_id=item["equipment_id"]
        ).first()

        if existing is None:
            db.add(Equipment(**item))

    db.commit()
    print("Equipment records inserted successfully!")

finally:
    db.close()
