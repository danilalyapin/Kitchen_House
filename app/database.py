from pathlib import Path
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker

BASE_DIR = Path(__file__).resolve().parent
DATABASE_URL = os.getenv("KH_DATABASE_URL", f"sqlite:///{BASE_DIR / 'kitchen_house.db'}")

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


class Base(DeclarativeBase):
    pass


def init_db() -> None:
    # Импорт нужен, чтобы SQLAlchemy зарегистрировал модели перед созданием таблиц.
    from app import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
