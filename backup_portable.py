"""Portable Backup Packager for VideoClipModel Studio (05).

Bundles source code, SQLite DB, .env.example, FlowForge/n8n integrations,
Docker/VPS configs, and SKILL.md into a single timestamped ZIP archive for
new PC migration or Ubuntu VPS deployment.
"""

from __future__ import annotations

import shutil
import zipfile
from datetime import datetime
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
BACKUPS_DIR = PROJECT_ROOT / "backups"
GLOBAL_SKILL = Path.home() / ".gemini" / "config" / "skills" / "videoclipmodel-studio" / "SKILL.md"
LOCAL_SKILL = PROJECT_ROOT / ".agents" / "skills" / "videoclipmodel-studio" / "SKILL.md"

EXCLUDE_DIRS = {".venv", "__pycache__", ".pytest_cache", "backups", "logs", ".git"}
EXCLUDE_SUFFIXES = {".pyc", ".pyo", ".tmp"}


def sync_skills() -> None:
    if LOCAL_SKILL.exists():
        GLOBAL_SKILL.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(LOCAL_SKILL, GLOBAL_SKILL)
    elif GLOBAL_SKILL.exists():
        LOCAL_SKILL.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(GLOBAL_SKILL, LOCAL_SKILL)


def sync_integration_jsons() -> None:
    try:
        from app import database as db_mod
        from app.database import init_db
        from app.main import app
        from app.services.json_sync import sync_all_integration_jsons

        init_db()
        db = db_mod.SessionLocal()
        try:
            sync_all_integration_jsons(app=app, db=db)
        finally:
            db.close()
    except Exception as exc:
        print(f"[WARN] Could not auto-sync integration JSON files: {exc}")


def create_backup(include_outputs: bool = False) -> Path:
    sync_skills()
    sync_integration_jsons()
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_path = BACKUPS_DIR / f"VideoClipModel_Portable_{stamp}.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in PROJECT_ROOT.rglob("*"):
            rel = path.relative_to(PROJECT_ROOT)
            if any(part in EXCLUDE_DIRS for part in rel.parts):
                continue
            if not include_outputs and rel.parts and rel.parts[0] in ("outputs", "media") and path.name != ".gitkeep":
                continue
            if path.is_file() and path.suffix.lower() not in EXCLUDE_SUFFIXES:
                zf.write(path, arcname=str(Path("videoclipmodel") / rel))

    return zip_path


if __name__ == "__main__":
    archive = create_backup(include_outputs=False)
    print(f"[OK] Portable backup created: {archive} ({archive.stat().st_size:,} bytes)")
