from contextlib import contextmanager
from typing import Generator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


DATABASE_URL = f"sqlite:///{settings.db_path}"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False, "timeout": 15.0},
    pool_size=10,
    max_overflow=20,
    pool_timeout=15,
    pool_pre_ping=True,
    future=True,
)


@event.listens_for(engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record):
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL;")
    cursor.execute("PRAGMA synchronous=NORMAL;")
    cursor.execute("PRAGMA busy_timeout=15000;")
    cursor.execute("PRAGMA foreign_keys=ON;")
    cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def init_db() -> None:
    from . import models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _run_sqlite_migrations()


def _run_sqlite_migrations() -> None:
    """Apply idempotent additive column migrations for existing SQLite databases."""
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(printers)")).fetchall()
        }
        if cols and "connection_mode" not in cols:
            conn.execute(
                text("ALTER TABLE printers ADD COLUMN connection_mode VARCHAR(16) NOT NULL DEFAULT 'lan'")
            )

        job_cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(print_jobs)")).fetchall()
        }
        if job_cols and "tracking_mode" not in job_cols:
            conn.execute(
                text(
                    "ALTER TABLE print_jobs ADD COLUMN tracking_mode VARCHAR(32) NOT NULL DEFAULT 'percent_estimate'"
                )
            )


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
