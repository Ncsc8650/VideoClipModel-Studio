"""Shared pytest fixtures: isolated SQLite DB, temp media/output directories, synthetic test media."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.config import get_settings
from app.database import init_db, reconfigure_database


def generate_test_png(path: Path, color: tuple[int, int, int], size: tuple[int, int] = (1280, 720)) -> Path:
    img = Image.new("RGB", size, color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, size[0] - 40, size[1] - 40], outline=(255, 255, 255), width=6)
    img.save(path, format="PNG")
    return path


def generate_test_watermark(path: Path) -> Path:
    img = Image.new("RGBA", (160, 60), color=(99, 102, 241, 220))
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 4, 155, 55], outline=(255, 255, 255, 255), width=3)
    img.save(path, format="PNG")
    return path


def generate_test_wav(path: Path, duration_sec: float = 1.6, freq_hz: float = 440.0, amp: float = 0.25) -> Path:
    sample_rate = 48000
    n_samples = int(sample_rate * duration_sec)
    with wave.open(str(path), "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_samples):
            val = int(amp * 32767 * math.sin(2 * math.pi * freq_hz * i / sample_rate))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return path


@pytest.fixture()
def client(tmp_path: Path, monkeypatch):
    db_file = tmp_path / "test.db"
    media_dir = tmp_path / "media"
    outputs_dir = tmp_path / "outputs"
    data_dir = tmp_path / "data"
    for d in (media_dir, outputs_dir, data_dir):
        d.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    monkeypatch.setenv("MEDIA_DIR", str(media_dir))
    monkeypatch.setenv("OUTPUTS_DIR", str(outputs_dir))
    monkeypatch.setenv("VIDEOCLIP_API_KEY", "")
    monkeypatch.setenv("AUTH_ENABLED", "false")
    monkeypatch.setenv("DISABLE_AUTO_JSON_SYNC", "true")
    monkeypatch.setenv("GEMINI_API_KEY", "")
    monkeypatch.setenv("FAL_API_KEY", "")
    monkeypatch.setenv("RUNWAY_API_KEY", "")
    monkeypatch.setenv("LOCAL_GPU_WORKER_URL", "")

    get_settings.cache_clear()
    reconfigure_database(f"sqlite:///{db_file.as_posix()}")
    init_db()

    from app.main import create_app

    app = create_app()
    with TestClient(app) as tc:
        yield tc

    from app import database

    database.engine.dispose()


@pytest.fixture()
def sample_assets(tmp_path: Path) -> Dict[str, Path]:
    return {
        "img1": generate_test_png(tmp_path / "scene1.png", (30, 58, 138)),
        "img2": generate_test_png(tmp_path / "scene2.png", (16, 120, 95)),
        "vo1": generate_test_wav(tmp_path / "vo1.wav", duration_sec=1.5, freq_hz=440.0, amp=0.35),
        "vo2": generate_test_wav(tmp_path / "vo2.wav", duration_sec=1.4, freq_hz=523.25, amp=0.35),
        "sfx1": generate_test_wav(tmp_path / "sfx1.wav", duration_sec=0.4, freq_hz=880.0, amp=0.2),
        "bgm": generate_test_wav(tmp_path / "bgm.wav", duration_sec=2.0, freq_hz=220.0, amp=0.25),
        "watermark": generate_test_watermark(tmp_path / "watermark.png"),
    }
