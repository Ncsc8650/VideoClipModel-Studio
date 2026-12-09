"""SQLAlchemy 2.0 database setup supporting SQLite (Local) and PostgreSQL (VPS)."""

from __future__ import annotations

from typing import Generator

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _build_engine(database_url: str):
    is_sqlite = database_url.startswith("sqlite")
    connect_args = {"check_same_thread": False} if is_sqlite else {}
    engine = create_engine(
        database_url,
        connect_args=connect_args,
        pool_pre_ping=True,
        future=True,
    )
    if is_sqlite:
        @event.listens_for(engine, "connect")
        def _set_sqlite_pragma(dbapi_connection, _connection_record):
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
    return engine


_settings = get_settings()
engine = _build_engine(_settings.database_url)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def reconfigure_database(database_url: str) -> None:
    """Reconfigure engine and SessionLocal (used in tests or runtime switches)."""
    global engine, SessionLocal
    engine.dispose()
    engine = _build_engine(database_url)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def _run_lightweight_migrations() -> None:
    """Safely add new columns to existing SQLite/Postgres databases without data loss."""
    inspector = inspect(engine)
    tables = set(inspector.get_table_names())
    with engine.begin() as conn:
        for table_name in ("projects", "rendered_videos"):
            if table_name in tables:
                cols = {c["name"] for c in inspector.get_columns(table_name)}
                if "owner_id" not in cols:
                    conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN owner_id VARCHAR(40)"))
        if "projects" in tables:
            p_cols = {c["name"] for c in inspector.get_columns("projects")}
            if "image_fit_mode" not in p_cols:
                conn.execute(text("ALTER TABLE projects ADD COLUMN image_fit_mode VARCHAR(24) DEFAULT 'contain_blur'"))


def init_db() -> None:
    import app.models  # noqa: F401
    Base.metadata.create_all(bind=engine)
    _run_lightweight_migrations()


def get_db() -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
