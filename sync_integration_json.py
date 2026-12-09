"""CLI tool to regenerate all external-program integration JSON files on demand."""

from __future__ import annotations

from app import database as db_mod
from app.database import init_db
from app.main import app
from app.services.json_sync import sync_all_integration_jsons


def main() -> None:
    init_db()
    db = db_mod.SessionLocal()
    try:
        written = sync_all_integration_jsons(app=app, db=db)
    finally:
        db.close()

    print("[OK] Synchronized all integration JSON files:")
    for key, path in written.items():
        print(f"  - {key:20s}: {path}")


if __name__ == "__main__":
    main()
