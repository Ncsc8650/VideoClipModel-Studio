"""Thai-ready SRT and ASS subtitle generator with safe-zone presets and HarfBuzz/libass formatting."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Tuple

from app.services.ffmpeg_utils import resolve_thai_font


# Thai combining marks (upper/lower vowels, tone marks, thanthakhat) that must never start a new line
THAI_COMBINING_CHARS = set(
    "\u0e31\u0e34\u0e35\u0e36\u0e37\u0e38\u0e39\u0e3a"
    "\u0e47\u0e48\u0e49\u0e4a\u0e4b\u0e4c\u0e4d\u0e4e"
)


@dataclass
class SubtitleCue:
    index: int
    start_sec: float
    end_sec: float
    text: str


def _visible_thai_len(text: str) -> int:
    """Count visual character columns excluding zero-width Thai combining marks."""
    return sum(1 for ch in text if ch not in THAI_COMBINING_CHARS)


def wrap_thai_text(text: str, max_chars: int = 34) -> List[str]:
    """Wrap Thai/English text cleanly without breaking Thai combining marks or English words."""
    raw = " ".join(text.strip().split())
    if not raw:
        return []
    if _visible_thai_len(raw) <= max_chars:
        return [raw]

    lines: List[str] = []
    remaining = raw
    while remaining:
        if _visible_thai_len(remaining) <= max_chars:
            lines.append(remaining.strip())
            break

        # Find cut index corresponding to max_chars visible glyphs
        vis = 0
        cut_idx = 0
        for i, ch in enumerate(remaining):
            if ch not in THAI_COMBINING_CHARS:
                vis += 1
            if vis > max_chars:
                cut_idx = i
                break
        if cut_idx == 0:
            cut_idx = len(remaining)

        # Backtrack to a space if reasonably close to the break point
        window_start = max(1, cut_idx - 12)
        space_pos = remaining.rfind(" ", window_start, cut_idx + 1)
        if space_pos > window_start:
            cut_idx = space_pos
        else:
            # Never start the next line with a Thai combining mark
            while cut_idx < len(remaining) and remaining[cut_idx] in THAI_COMBINING_CHARS:
                cut_idx += 1

        chunk = remaining[:cut_idx].strip()
        if chunk:
            lines.append(chunk)
        remaining = remaining[cut_idx:].strip()

    return lines


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _format_ass_time(seconds: float) -> str:
    cs_total = max(0, int(round(seconds * 100)))
    hours, rem = divmod(cs_total, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours:d}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _split_long_cue(cue: SubtitleCue, max_chars_per_line: int, max_lines_per_card: int = 2) -> List[SubtitleCue]:
    """Split long narration cues into multiple timed cards so captions stay readable."""
    wrapped = wrap_thai_text(cue.text, max_chars=max_chars_per_line)
    if not wrapped:
        return []
    if len(wrapped) <= max_lines_per_card:
        return [SubtitleCue(cue.index, cue.start_sec, cue.end_sec, "\n".join(wrapped))]

    groups: List[str] = []
    for i in range(0, len(wrapped), max_lines_per_card):
        groups.append("\n".join(wrapped[i : i + max_lines_per_card]))

    total_weight = sum(max(1, _visible_thai_len(g)) for g in groups)
    duration = max(0.2, cue.end_sec - cue.start_sec)
    cursor = cue.start_sec
    result: List[SubtitleCue] = []
    for idx, grp in enumerate(groups):
        weight = max(1, _visible_thai_len(grp))
        seg_dur = duration * (weight / total_weight)
        end_t = cue.end_sec if idx == len(groups) - 1 else cursor + seg_dur
        result.append(SubtitleCue(index=0, start_sec=cursor, end_sec=end_t, text=grp))
        cursor = end_t
    return result


def build_subtitle_files(
    cues: List[SubtitleCue],
    output_dir: Path,
    base_name: str,
    width: int,
    height: int,
    aspect_ratio: str = "16:9",
    style_name: str = "youtube_clean",
    subtitle_config: Dict[str, Any] | None = None,
) -> Tuple[Path, Path]:
    """Generate both .srt and styled .ass files ready for YouTube upload and FFmpeg libass burn-in."""
    cfg = subtitle_config or {}
    font_name = resolve_thai_font(str(cfg.get("font_name") or ""))
    position = str(cfg.get("position") or "bottom")
    max_chars = int(cfg.get("max_chars_per_line") or (22 if aspect_ratio == "9:16" else 36))

    # Scale defaults gracefully for portrait/square/4k
    scale_factor = height / 1080.0
    base_font_size = int(cfg.get("font_size") or (56 if aspect_ratio == "9:16" else 46))
    font_size = max(24, int(round(base_font_size * (1.0 if height <= 1920 else scale_factor * 0.65))))

    # Safe-Zone MarginV (TikTok/Reels 9:16 bottom UI occupies ~260px on 1080x1920)
    default_margin_v = 260 if aspect_ratio == "9:16" else 68
    margin_v = int(cfg.get("margin_v") or default_margin_v)
    margin_lr = 70 if aspect_ratio == "9:16" else 90
    outline = float(cfg.get("outline", 2.8))
    shadow = float(cfg.get("shadow", 1.6))

    alignment = {"bottom": 2, "middle": 5, "top": 8}.get(position, 2)

    # ASS colors use &HAABBGGRR format
    if style_name == "tiktok_bold_box":
        bold = -1
        border_style = 3  # Opaque box background
        primary_color = "&H00FFFFFF"
        outline_color = "&H99000000"  # Semi-transparent black box
        back_color = "&H99000000"
        outline = max(outline, 10.0)
        shadow = 0.0
    elif style_name == "minimal":
        bold = 0
        border_style = 1
        primary_color = "&H00F8FAFC"
        outline_color = "&H80000000"
        back_color = "&H40000000"
        outline = min(outline, 1.5)
        shadow = 1.0
    else:  # youtube_clean
        bold = -1
        border_style = 1
        primary_color = "&H00FFFFFF"
        outline_color = "&H00101010"
        back_color = "&H80000000"

    expanded_cues: List[SubtitleCue] = []
    idx_counter = 1
    for cue in cues:
        if not cue.text or not cue.text.strip():
            continue
        for sub_cue in _split_long_cue(cue, max_chars_per_line=max_chars):
            sub_cue.index = idx_counter
            expanded_cues.append(sub_cue)
            idx_counter += 1

    # Write SRT
    srt_path = output_dir / f"{base_name}.srt"
    srt_lines: List[str] = []
    for c in expanded_cues:
        srt_lines.append(str(c.index))
        srt_lines.append(f"{_format_srt_time(c.start_sec)} --> {_format_srt_time(c.end_sec)}")
        srt_lines.append(c.text)
        srt_lines.append("")
    srt_path.write_text("\n".join(srt_lines), encoding="utf-8-sig")

    # Write ASS (UTF-8 with BOM for maximum libass compatibility on Windows & Linux)
    ass_path = output_dir / f"{base_name}.ass"
    ass_header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {width}
PlayResY: {height}
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{font_name},{font_size},{primary_color},&H0000FFFF,{outline_color},{back_color},{bold},0,0,0,100,100,0,0,{border_style},{outline:.1f},{shadow:.1f},{alignment},{margin_lr},{margin_lr},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    ass_events: List[str] = []
    for c in expanded_cues:
        ass_text = r"\N".join(_escape_ass_text(line) for line in c.text.splitlines())
        ass_events.append(
            f"Dialogue: 0,{_format_ass_time(c.start_sec)},{_format_ass_time(c.end_sec)},Default,,0,0,0,,{ass_text}"
        )

    ass_path.write_text(ass_header + "\n".join(ass_events) + "\n", encoding="utf-8-sig")
    return srt_path, ass_path
