
import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import declarative_base, sessionmaker


# ============================================================
# Project configuration
# ============================================================

BASE_DIR = Path(__file__).resolve().parent.parent

# Desktop application:
# Uses the Windows AppData directory when configured by Electron.
#
# Development:
# Falls back to the existing project/data directory.

configured_data_dir = os.environ.get("INDUSTRIALIQ_DATA_DIR")

if configured_data_dir:
    DATABASE_DIR = Path(configured_data_dir).expanduser().resolve()
else:
    DATABASE_DIR = BASE_DIR / "data"

DATABASE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = DATABASE_DIR / "industrialiq.db"

# SQLite connection URL
DATABASE_URL = f"sqlite:///{DATABASE_PATH.as_posix()}"


# ============================================================
# Database engine
# ============================================================

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)


# ============================================================
# Database session
# ============================================================

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


# ============================================================
# SQLAlchemy declarative base
# ============================================================

Base = declarative_base()
