
from src.database import engine, Base
from src.models import Equipment

Base.metadata.create_all(bind=engine)

print("Equipment table created successfully!")
