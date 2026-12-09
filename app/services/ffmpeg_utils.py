"""FFmpeg & FFprobe discovery, probing, Thai font detection, and preset helpers."""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from app.config import get_settings


ASPECT_DIMENSIONS: Dict[str, Dict[str, Tuple[int, int]]] = {
    "16:9": {"720p": (1280, 720), "1080p": (1920, 1080), "4k": (3840, 2160)},
    "9:16": {"720p": (720, 1280), "1080p": (1080, 1920), "4k": (2160, 3840)},
    "1:1": {"720p": (720, 720), "1080p": (1080, 1080), "4k": (2160, 2160)},
    "4:5": {"720p": (720, 900), "1080p": (1080, 1350), "4k": (2160, 2700)},
}


def get_target_dimensions(aspect_ratio: str, resolution: str = "1080p") -> Tuple[int, int]:
    ratio_map = ASPECT_DIMENSIONS.get(aspect_ratio, ASPECT_DIMENSIONS["16:9"])
    return ratio_map.get(resolution, ratio_map["1080p"])


def _search_windows_binary(exe_name: str) -> Optional[str]:
    if platform.system() != "Windows":
        return None
    local_app = os.environ.get("LOCALAPPDATA", "")
    candidates: list[Path] = []
    if local_app:
        winget_links = Path(local_app) / "Microsoft" / "WinGet" / "Links" / exe_name
        candidates.append(winget_links)
        winget_pkgs = Path(local_app) / "Microsoft" / "WinGet" / "Packages"
        if winget_pkgs.exists():
            for p in winget_pkgs.glob(f"Gyan.FFmpeg*/**/bin/{exe_name}"):
                candidates.append(p)
            for p in winget_pkgs.glob(f"*ffmpeg*/**/{exe_name}"):
                candidates.append(p)
    for static_dir in (
        Path(r"C:\ffmpeg\bin"),
        Path(r"C:\Program Files\ffmpeg\bin"),
        Path(r"C:\ProgramData\chocolatey\bin"),
    ):
        candidates.append(static_dir / exe_name)

    for cand in candidates:
        if cand.exists() and cand.is_file():
            return str(cand)
    return None


def find_ffmpeg_bin() -> Optional[str]:
    settings = get_settings()
    if settings.ffmpeg_bin and Path(settings.ffmpeg_bin).exists():
        return settings.ffmpeg_bin
    found = shutil.which("ffmpeg")
    if found:
        return found
    return _search_windows_binary("ffmpeg.exe")


def find_ffprobe_bin() -> Optional[str]:
    settings = get_settings()
    if settings.ffprobe_bin and Path(settings.ffprobe_bin).exists():
        return settings.ffprobe_bin
    found = shutil.which("ffprobe")
    if found:
        return found
    ffmpeg_path = find_ffmpeg_bin()
    if ffmpeg_path:
        sibling_name = "ffprobe.exe" if platform.system() == "Windows" else "ffprobe"
        sibling = Path(ffmpeg_path).resolve().parent / sibling_name
        if sibling.exists():
            return str(sibling)
    return _search_windows_binary("ffprobe.exe")


def get_ffmpeg_info() -> Dict[str, Any]:
    ffmpeg_bin = find_ffmpeg_bin()
    ffprobe_bin = find_ffprobe_bin()
    version_line = ""
    if ffmpeg_bin:
        try:
            proc = subprocess.run(
                [ffmpeg_bin, "-version"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            if proc.returncode == 0 and proc.stdout:
                version_line = proc.stdout.splitlines()[0].strip()
        except Exception:
            version_line = ""
    return {
        "ffmpeg_available": bool(ffmpeg_bin),
        "ffprobe_available": bool(ffprobe_bin),
        "ffmpeg_path": ffmpeg_bin,
        "ffprobe_path": ffprobe_bin,
        "version": version_line,
        "thai_font": resolve_thai_font(),
    }


def resolve_thai_font(preferred: str = "") -> str:
    """Select an installed Thai-capable font that works cleanly with libass/HarfBuzz."""
    if preferred and preferred.strip():
        return preferred.strip()

    if platform.system() == "Windows":
        fonts_dir = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
        windows_candidates = [
            ("leelawad.ttf", "Leelawadee UI"),
            ("leelawdb.ttf", "Leelawadee UI"),
            ("tahoma.ttf", "Tahoma"),
            ("angsana.ttc", "Angsana New"),
            ("cordia.ttc", "Cordia New"),
        ]
        for filename, font_name in windows_candidates:
            if (fonts_dir / filename).exists():
                return font_name
        return "Tahoma"

    # Linux / Ubuntu VPS (Docker installs fonts-noto-core & fonts-thai-tlwg)
    linux_candidates = [
        ("/usr/share/fonts/truetype/noto/NotoSansThai-Regular.ttf", "Noto Sans Thai"),
        ("/usr/share/fonts/truetype/tlwg/Garuda.ttf", "Garuda"),
        ("/usr/share/fonts/truetype/tlwg/Loma.ttf", "Loma"),
        ("/usr/share/fonts/truetype/tlwg/Waree.ttf", "Waree"),
        ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "DejaVu Sans"),
    ]
    for path_str, font_name in linux_candidates:
        if Path(path_str).exists():
            return font_name
    return "Noto Sans Thai"


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape file paths for FFmpeg filter arguments (handles Windows drive colon D\\:/...)."""
    posix = Path(path).resolve().as_posix()
    escaped = posix.replace("\\", "/").replace(":", r"\:").replace("'", r"\'")
    return escaped


def probe_media(path: Path | str) -> Dict[str, Any]:
    """Run ffprobe on a media file and return parsed JSON metadata."""
    ffprobe_bin = find_ffprobe_bin()
    if not ffprobe_bin:
        raise RuntimeError("FFPROBE_NOT_FOUND: ffprobe binary is not available on this system.")
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Media file not found: {target}")

    proc = subprocess.run(
        [
            ffprobe_bin,
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(target),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"FFPROBE_FAILED: {(proc.stderr or '').strip()}")
    return json.loads(proc.stdout or "{}")


def get_media_duration(path: Path | str) -> float:
    data = probe_media(path)
    fmt = data.get("format") or {}
    if "duration" in fmt and fmt["duration"] is not None:
        return float(fmt["duration"])
    for stream in data.get("streams") or []:
        if "duration" in stream and stream["duration"] is not None:
            return float(stream["duration"])
    return 0.0


def has_audio_stream(path: Path | str) -> bool:
    data = probe_media(path)
    return any(s.get("codec_type") == "audio" for s in (data.get("streams") or []))


IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tiff", ".tif"}


def get_media_dimensions(path: Path | str) -> Optional[Tuple[int, int]]:
    """Return effective (width, height) accounting for EXIF orientation on images."""
    target = Path(path)
    if not target.exists():
        return None
    if target.suffix.lower() in IMAGE_EXTENSIONS:
        try:
            from PIL import Image, ImageOps

            with Image.open(target) as im:
                transposed = ImageOps.exif_transpose(im)
                return int(transposed.width), int(transposed.height)
        except Exception:
            pass
    try:
        data = probe_media(target)
        for stream in data.get("streams") or []:
            if stream.get("codec_type") == "video" and stream.get("width") and stream.get("height"):
                w, h = int(stream["width"]), int(stream["height"])
                rot = 0
                for sd in stream.get("side_data_list") or []:
                    if "rotation" in sd:
                        try:
                            rot = abs(int(sd["rotation"]))
                        except Exception:
                            pass
                if rot in (90, 270):
                    return h, w
                return w, h
    except Exception:
        return None
    return None
