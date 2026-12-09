"""Pro 3-Track Audio Mixing Engine (Voiceover + SFX + BGM) with Auto-Ducking and -14 LUFS Normalization."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.services.ffmpeg_utils import find_ffmpeg_bin


@dataclass
class AudioSceneItem:
    start_sec: float
    duration_sec: float
    voice_path: Optional[str] = None
    sfx_path: Optional[str] = None
    sfx_volume_db: float = -6.0


def mix_timeline_audio(
    scene_items: List[AudioSceneItem],
    total_duration: float,
    output_audio_path: Path,
    bgm_path: Optional[str] = None,
    audio_config: Optional[Dict[str, Any]] = None,
    log_cb: Optional[Callable[[str], None]] = None,
) -> Path:
    """Mix Voiceover + SFX + BGM with FFmpeg sidechaincompress Auto-Ducking and -14 LUFS loudness normalization."""
    ffmpeg_bin = find_ffmpeg_bin()
    if not ffmpeg_bin:
        raise RuntimeError("FFMPEG_NOT_FOUND: ffmpeg binary is not available.")

    cfg = audio_config or {}
    ducking_enabled = bool(cfg.get("ducking_enabled", True))
    bgm_volume_db = float(cfg.get("bgm_volume_db", -14.0))
    duck_threshold = float(cfg.get("duck_threshold", 0.03))
    duck_ratio = float(cfg.get("duck_ratio", 6.0))
    duck_attack_ms = int(cfg.get("duck_attack_ms", 40))
    duck_release_ms = int(cfg.get("duck_release_ms", 450))
    normalize_lufs = bool(cfg.get("normalize_lufs", True))
    target_lufs = float(cfg.get("target_lufs", -14.0))
    fade_in_sec = max(0.0, float(cfg.get("fade_in_sec", 0.5)))
    fade_out_sec = max(0.0, float(cfg.get("fade_out_sec", 1.5)))

    total_duration = max(0.5, total_duration)

    cmd: List[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    filter_parts: List[str] = []

    # Input 0: base silent stereo canvas of exact total_duration
    cmd += [
        "-f",
        "lavfi",
        "-t",
        f"{total_duration:.3f}",
        "-i",
        "anullsrc=r=48000:cl=stereo",
    ]
    input_idx = 1

    vo_labels: List[str] = []
    sfx_labels: List[str] = []

    for item in scene_items:
        delay_ms = max(0, int(round(item.start_sec * 1000)))
        if item.voice_path and Path(item.voice_path).exists():
            cmd += ["-i", str(Path(item.voice_path).resolve())]
            lbl = f"vo_{input_idx}"
            filter_parts.append(
                f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"adelay={delay_ms}|{delay_ms},apad=whole_dur={total_duration:.3f},"
                f"atrim=0:{total_duration:.3f}[{lbl}]"
            )
            vo_labels.append(f"[{lbl}]")
            input_idx += 1

        if item.sfx_path and Path(item.sfx_path).exists():
            cmd += ["-i", str(Path(item.sfx_path).resolve())]
            lbl = f"sfx_{input_idx}"
            filter_parts.append(
                f"[{input_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"volume={item.sfx_volume_db:.1f}dB,"
                f"adelay={delay_ms}|{delay_ms},apad=whole_dur={total_duration:.3f},"
                f"atrim=0:{total_duration:.3f}[{lbl}]"
            )
            sfx_labels.append(f"[{lbl}]")
            input_idx += 1

    has_bgm = bool(bgm_path and Path(bgm_path).exists())
    bgm_idx: Optional[int] = None
    if has_bgm:
        cmd += ["-stream_loop", "-1", "-i", str(Path(bgm_path).resolve())]
        bgm_idx = input_idx
        input_idx += 1

    # Build Voiceover bus
    has_vo = len(vo_labels) > 0
    if has_vo:
        if len(vo_labels) == 1:
            filter_parts.append(f"{vo_labels[0]}acopy[vo_bus]")
        else:
            filter_parts.append(
                f"{''.join(vo_labels)}amix=inputs={len(vo_labels)}:duration=first:normalize=0[vo_bus]"
            )
    else:
        filter_parts.append("[0:a]acopy[vo_bus]")

    # Build SFX bus
    has_sfx = len(sfx_labels) > 0
    if has_sfx:
        if len(sfx_labels) == 1:
            filter_parts.append(f"{sfx_labels[0]}acopy[sfx_bus]")
        else:
            filter_parts.append(
                f"{''.join(sfx_labels)}amix=inputs={len(sfx_labels)}:duration=first:normalize=0[sfx_bus]"
            )

    mix_inputs: List[str] = []
    if has_vo and has_bgm and ducking_enabled:
        # Split voiceover bus into main audio + sidechain trigger for Auto-Ducking
        filter_parts.append("[vo_bus]asplit=2[vo_main][vo_sc]")
        filter_parts.append(
            f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
            f"atrim=0:{total_duration:.3f},asetpts=PTS-STARTPTS,"
            f"volume={bgm_volume_db:.1f}dB[bgm_raw]"
        )
        filter_parts.append(
            f"[bgm_raw][vo_sc]sidechaincompress="
            f"threshold={duck_threshold:.4f}:ratio={duck_ratio:.2f}:"
            f"attack={duck_attack_ms}:release={duck_release_ms}:makeup=1[bgm_ready]"
        )
        mix_inputs.extend(["[vo_main]", "[bgm_ready]"])
        if log_cb:
            log_cb(f"Audio Mixer: Auto-Ducking enabled (BGM {bgm_volume_db} dB, ratio {duck_ratio}:1)")
    else:
        mix_inputs.append("[vo_bus]")
        if has_bgm:
            filter_parts.append(
                f"[{bgm_idx}:a]aresample=48000,aformat=channel_layouts=stereo,"
                f"atrim=0:{total_duration:.3f},asetpts=PTS-STARTPTS,"
                f"volume={bgm_volume_db:.1f}dB[bgm_ready]"
            )
            mix_inputs.append("[bgm_ready]")

    if has_sfx:
        mix_inputs.append("[sfx_bus]")

    if len(mix_inputs) == 1:
        filter_parts.append(f"{mix_inputs[0]}acopy[pre_master]")
    else:
        filter_parts.append(
            f"{''.join(mix_inputs)}amix=inputs={len(mix_inputs)}:duration=first:normalize=0[pre_master]"
        )

    # Fade in/out + Loudness Normalization (-14 LUFS)
    post_chain: List[str] = []
    if fade_in_sec > 0 and total_duration > fade_in_sec:
        post_chain.append(f"afade=t=in:st=0:d={fade_in_sec:.2f}")
    if fade_out_sec > 0 and total_duration > fade_out_sec:
        fade_start = max(0.0, total_duration - fade_out_sec)
        post_chain.append(f"afade=t=out:st={fade_start:.2f}:d={fade_out_sec:.2f}")

    # Apply loudnorm only when there is actual audio (avoid amplifying pure silence)
    if normalize_lufs and (has_vo or has_bgm or has_sfx):
        post_chain.append(f"loudnorm=I={target_lufs:.1f}:TP=-1.5:LRA=11")
        if log_cb:
            log_cb(f"Audio Mixer: Applying Loudness Normalization ({target_lufs:.1f} LUFS)")

    if post_chain:
        filter_parts.append(f"[pre_master]{','.join(post_chain)}[aout]")
    else:
        filter_parts.append("[pre_master]acopy[aout]")

    cmd += [
        "-filter_complex",
        ";".join(filter_parts),
        "-map",
        "[aout]",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(output_audio_path),
    ]

    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=300,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"AUDIO_MIX_FAILED: {proc.stderr.strip()}")

    return output_audio_path
