"""Mode 1: FFmpeg Smart Video Assembler (Ken Burns, xfade, Thai ASS Burn-in, Watermark, Intro/Outro)."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from app.services.audio_mixer import AudioSceneItem, mix_timeline_audio
from app.services.ffmpeg_utils import (
    escape_ffmpeg_filter_path,
    find_ffmpeg_bin,
    get_media_dimensions,
    get_media_duration,
    get_target_dimensions,
    has_audio_stream,
    probe_media,
)
from app.services.provenance import build_provenance_manifest
from app.services.subtitles import SubtitleCue, build_subtitle_files


VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}


class CancelledRenderError(RuntimeError):
    """Raised when a render job is cooperatively cancelled."""


@dataclass
class AssemblyScene:
    scene_order: int
    title: str
    narration_text: str
    subtitle_text: str
    visual_type: str
    visual_path: Optional[str]
    visual_prompt: str
    ai_video_adapter: str
    voice_audio_path: Optional[str]
    voice_provenance: Dict[str, Any]
    sfx_audio_path: Optional[str]
    sfx_volume_db: float
    duration_sec: Optional[float]
    motion_effect: str
    motion_intensity: float
    transition_type: str
    transition_duration: float


@dataclass
class AssemblyResult:
    video_path: Path
    srt_path: Optional[Path]
    ass_path: Optional[Path]
    provenance_json_path: Path
    provenance_txt_path: Path
    provenance_manifest: Dict[str, Any]
    width: int
    height: int
    duration_sec: float
    file_size_bytes: int


def _run_ffmpeg(
    cmd: List[str],
    is_cancelled: Callable[[], bool],
    timeout_sec: int = 600,
) -> None:
    if is_cancelled():
        raise CancelledRenderError("Render cancelled before step execution.")

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        while proc.poll() is None:
            if is_cancelled():
                proc.terminate()
                try:
                    proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    proc.kill()
                raise CancelledRenderError("Render job was cancelled by user.")
            try:
                proc.wait(timeout=0.25)
            except subprocess.TimeoutExpired:
                continue
        _, stderr = proc.communicate(timeout=5)
        if proc.returncode != 0:
            raise RuntimeError(f"FFMPEG_FAILED: {(stderr or '').strip()[-800:]}")
    finally:
        if proc.poll() is None:
            proc.kill()


def _ken_burns_filter(
    width: int,
    height: int,
    fps: int,
    duration: float,
    motion_effect: str,
    intensity: float,
) -> str:
    """Build smooth CPU-friendly Ken Burns filter chain for still images."""
    total_frames = max(1, int(round(duration * fps)))
    amp = max(0.02, min(0.35, intensity or 0.12))

    if motion_effect == "static":
        return (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},setsar=1,fps={fps},format=yuv420p"
        )

    # Upscale source slightly before zoompan for smoother subpixel panning/zooming
    up_w = int(round(width * 1.25))
    up_h = int(round(height * 1.25))
    max_zoom = 1.0 + amp
    prog = f"on/{max(1, total_frames - 1)}"

    if motion_effect == "zoom_out":
        z_expr = f"{max_zoom:.4f}-({amp:.4f})*({prog})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion_effect == "pan_left":
        z_expr = f"{max_zoom:.4f}"
        x_expr = f"(iw-iw/zoom)*(1-({prog}))"
        y_expr = "ih/2-(ih/zoom/2)"
    elif motion_effect == "pan_right":
        z_expr = f"{max_zoom:.4f}"
        x_expr = f"(iw-iw/zoom)*({prog})"
        y_expr = "ih/2-(ih/zoom/2)"
    else:  # zoom_in (default)
        z_expr = f"1.0+({amp:.4f})*({prog})"
        x_expr = "iw/2-(iw/zoom/2)"
        y_expr = "ih/2-(ih/zoom/2)"

    return (
        f"scale={up_w}:{up_h}:force_original_aspect_ratio=increase,"
        f"crop={up_w}:{up_h},"
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={width}x{height}:fps={fps},"
        f"setsar=1,format=yuv420p"
    )


def _render_scene_video_clip(
    ffmpeg_bin: str,
    scene: AssemblyScene,
    duration: float,
    width: int,
    height: int,
    fps: int,
    out_clip: Path,
    is_cancelled: Callable[[], bool],
    image_fit_mode: str = "contain_blur",
) -> Path:
    if not scene.visual_path or not Path(scene.visual_path).exists():
        raise ValueError(
            f"MISSING_SCENE_VISUAL: Scene #{scene.scene_order} ('{scene.title or 'Untitled'}') "
            "has no visual image or video file attached."
        )

    src_path = Path(scene.visual_path).resolve()
    is_video = scene.visual_type in ("video", "ai_video") or src_path.suffix.lower() in VIDEO_EXTENSIONS
    fit_mode = (image_fit_mode or "contain_blur").strip().lower()

    # Detect aspect ratio mismatch (e.g., portrait photo in landscape/square/4:5, or 3:4 in 9:16)
    dims = get_media_dimensions(src_path)
    dst_ar = width / max(1, height)
    src_ar = (dims[0] / max(1, dims[1])) if (dims and dims[1] > 0) else dst_ar
    ratio_mismatch = abs(src_ar - dst_ar) / max(0.01, dst_ar) > 0.04

    base_input = (
        ["-stream_loop", "-1", "-i", str(src_path)]
        if is_video
        else ["-loop", "1", "-i", str(src_path)]
    )

    if fit_mode != "cover" and ratio_mismatch:
        if fit_mode == "contain_black":
            vf = (
                f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,"
                f"fps={fps},setsar=1,format=yuv420p"
            )
            cmd = [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                *base_input, "-t", f"{duration:.3f}", "-an",
                "-vf", vf,
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                str(out_clip),
            ]
        else:
            # contain_blur: show 100% of portrait/mismatched image centered on a soft blurred background
            fc = (
                f"[0:v]split=2[bg_src][fg_src];"
                f"[bg_src]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},gblur=sigma=24,eq=brightness=-0.10,fps={fps}[bg];"
                f"[fg_src]scale={width}:{height}:force_original_aspect_ratio=decrease,fps={fps}[fg];"
                f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,format=yuv420p[vout]"
            )
            cmd = [
                ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
                *base_input, "-t", f"{duration:.3f}", "-an",
                "-filter_complex", fc, "-map", "[vout]",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                str(out_clip),
            ]
    elif is_video:
        vf = (
            f"scale={width}:{height}:force_original_aspect_ratio=increase,"
            f"crop={width}:{height},fps={fps},setsar=1,format=yuv420p"
        )
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            *base_input, "-t", f"{duration:.3f}", "-an",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(out_clip),
        ]
    else:
        vf = _ken_burns_filter(width, height, fps, duration, scene.motion_effect, scene.motion_intensity)
        cmd = [
            ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
            *base_input, "-t", f"{duration:.3f}", "-an",
            "-vf", vf,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
            str(out_clip),
        ]

    _run_ffmpeg(cmd, is_cancelled=is_cancelled)
    return out_clip


def _map_xfade_name(transition_type: str) -> Optional[str]:
    mapping = {
        "fade": "fadeblack",
        "crossfade": "fade",
        "slide_left": "slideleft",
        "wipe_left": "wipeleft",
        "cut": None,
    }
    return mapping.get(transition_type, "fade")


def _join_clips_with_transitions(
    ffmpeg_bin: str,
    clip_paths: List[Path],
    durations: List[float],
    transitions: List[tuple[str, float]],
    out_video: Path,
    is_cancelled: Callable[[], bool],
) -> tuple[Path, List[float]]:
    """Join scene video clips with xfade transitions and return exact start timestamp of each scene."""
    if len(clip_paths) == 1:
        shutil.copy2(clip_paths[0], out_video)
        return out_video, [0.0]

    # Compute clamped transition durations and exact start offsets
    scene_starts: List[float] = [0.0]
    effective_xfades: List[tuple[Optional[str], float]] = []
    cur_end = durations[0]

    for i in range(1, len(clip_paths)):
        t_type, t_dur = transitions[i - 1]
        xfade_name = _map_xfade_name(t_type)
        if xfade_name is None or t_dur <= 0.05:
            effective_xfades.append((None, 0.0))
            scene_starts.append(cur_end)
            cur_end += durations[i]
        else:
            clamped = min(t_dur, durations[i - 1] * 0.35, durations[i] * 0.35)
            effective_xfades.append((xfade_name, clamped))
            start_i = max(0.0, cur_end - clamped)
            scene_starts.append(start_i)
            cur_end = start_i + durations[i]

    all_cuts = all(xf is None for xf, _ in effective_xfades)
    if all_cuts:
        concat_list = out_video.parent / "concat_scenes.txt"
        concat_list.write_text(
            "\n".join(f"file '{p.resolve().as_posix()}'" for p in clip_paths),
            encoding="utf-8",
        )
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(out_video),
        ]
        _run_ffmpeg(cmd, is_cancelled=is_cancelled)
        return out_video, scene_starts

    # Chain xfade filter_complex (using 0.01s fade for any "cut" inside mixed transitions)
    cmd: List[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]
    for p in clip_paths:
        cmd += ["-i", str(p)]

    filters: List[str] = []
    prev_label = "[0:v]"
    for i in range(1, len(clip_paths)):
        xf_name, xf_dur = effective_xfades[i - 1]
        use_name = xf_name or "fade"
        use_dur = xf_dur if xf_name else 0.02
        offset = max(0.0, scene_starts[i])
        out_label = "[vjoined]" if i == len(clip_paths) - 1 else f"[vx{i}]"
        filters.append(
            f"{prev_label}[{i}:v]xfade=transition={use_name}:duration={use_dur:.3f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label

    cmd += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[vjoined]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        str(out_video),
    ]
    _run_ffmpeg(cmd, is_cancelled=is_cancelled)
    return out_video, scene_starts


def _normalize_wrapper_clip(
    ffmpeg_bin: str,
    src_path: Path,
    out_path: Path,
    width: int,
    height: int,
    fps: int,
    is_cancelled: Callable[[], bool],
) -> Path:
    """Normalize an Intro or Outro clip so it concatenates seamlessly with the main video."""
    src_has_audio = has_audio_stream(src_path)
    vf = (
        f"scale={width}:{height}:force_original_aspect_ratio=increase,"
        f"crop={width}:{height},fps={fps},setsar=1,format=yuv420p"
    )
    if src_has_audio:
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_path),
        ]
    else:
        dur = max(0.5, get_media_duration(src_path))
        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src_path),
            "-f",
            "lavfi",
            "-t",
            f"{dur:.3f}",
            "-i",
            "anullsrc=r=48000:cl=stereo",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-shortest",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_path),
        ]
    _run_ffmpeg(cmd, is_cancelled=is_cancelled)
    return out_path


def _watermark_overlay_expr(position: str, margin: int) -> str:
    return {
        "top_left": f"{margin}:{margin}",
        "top_right": f"W-w-{margin}:{margin}",
        "bottom_left": f"{margin}:H-h-{margin}",
        "bottom_right": f"W-w-{margin}:H-h-{margin}",
    }.get(position, f"W-w-{margin}:{margin}")


def assemble_video(
    *,
    video_id: str,
    project_id: str,
    title: str,
    scenes: List[AssemblyScene],
    aspect_ratio: str,
    resolution: str,
    fps: int,
    subtitle_style: str,
    subtitle_config: Dict[str, Any],
    audio_config: Dict[str, Any],
    bgm_path: Optional[str],
    bgm_metadata: Dict[str, Any],
    watermark_path: Optional[str],
    watermark_config: Dict[str, Any],
    intro_path: Optional[str],
    outro_path: Optional[str],
    output_dir: Path,
    progress_cb: Callable[[float, str, int, int], None],
    log_cb: Callable[[str], None],
    is_cancelled: Callable[[], bool],
    image_fit_mode: str = "contain_blur",
) -> AssemblyResult:
    """Execute the full Mode 1 FFmpeg Smart Video Assembly pipeline."""
    ffmpeg_bin = find_ffmpeg_bin()
    if not ffmpeg_bin:
        raise RuntimeError("FFMPEG_NOT_FOUND: ffmpeg binary is not installed or configured.")
    if not scenes:
        raise ValueError("NO_SCENES: At least one scene is required to render a video.")

    output_dir.mkdir(parents=True, exist_ok=True)
    width, height = get_target_dimensions(aspect_ratio, resolution)
    total_scenes = len(scenes)
    scene_padding = float((audio_config or {}).get("scene_padding_sec", 0.25))

    log_cb(f"Starting FFmpeg Assembly: {title} ({width}x{height} @ {fps}fps, {total_scenes} scenes)")
    progress_cb(5.0, "Probing audio & syncing storyboard timeline...", 0, total_scenes)

    # 1. Storyboard-to-Timeline Auto Sync (measure voiceover audio duration per scene)
    scene_durations: List[float] = []
    for idx, sc in enumerate(scenes):
        if sc.duration_sec is not None and sc.duration_sec > 0.1:
            dur = float(sc.duration_sec)
        elif sc.voice_audio_path and Path(sc.voice_audio_path).exists():
            vo_dur = get_media_duration(sc.voice_audio_path)
            dur = max(1.0, vo_dur + scene_padding)
            log_cb(f"Scene {idx + 1}: Auto-synced duration to voiceover ({vo_dur:.2f}s + {scene_padding:.2f}s)")
        elif sc.visual_path and Path(sc.visual_path).suffix.lower() in VIDEO_EXTENSIONS and Path(sc.visual_path).exists():
            vid_dur = get_media_duration(sc.visual_path)
            dur = max(1.0, vid_dur)
        else:
            dur = 3.5
        scene_durations.append(round(dur, 3))

    with tempfile.TemporaryDirectory(prefix=f"vcm_{video_id}_") as tmp_str:
        tmp_dir = Path(tmp_str)

        # 2. Render each scene clip with Ken Burns / video normalization
        clip_paths: List[Path] = []
        transitions: List[tuple[str, float]] = []
        for idx, (sc, dur) in enumerate(zip(scenes, scene_durations)):
            if is_cancelled():
                raise CancelledRenderError("Cancelled during scene rendering.")
            pct = 10.0 + (idx / max(1, total_scenes)) * 45.0
            progress_cb(pct, f"Rendering scene {idx + 1}/{total_scenes} ({sc.motion_effect})...", idx + 1, total_scenes)
            log_cb(f"Rendering Scene {idx + 1}/{total_scenes}: {dur:.2f}s | motion={sc.motion_effect}")
            clip_out = tmp_dir / f"scene_{idx:03d}.mp4"
            _render_scene_video_clip(
                ffmpeg_bin=ffmpeg_bin,
                scene=sc,
                duration=dur,
                width=width,
                height=height,
                fps=fps,
                out_clip=clip_out,
                is_cancelled=is_cancelled,
                image_fit_mode=image_fit_mode,
            )
            clip_paths.append(clip_out)
            transitions.append((sc.transition_type, sc.transition_duration))

        # 3. Join clips with xfade transitions
        progress_cb(60.0, "Applying scene transitions (xfade)...", total_scenes, total_scenes)
        joined_video = tmp_dir / "joined_video.mp4"
        _, scene_starts = _join_clips_with_transitions(
            ffmpeg_bin=ffmpeg_bin,
            clip_paths=clip_paths,
            durations=scene_durations,
            transitions=transitions,
            out_video=joined_video,
            is_cancelled=is_cancelled,
        )
        total_main_duration = scene_starts[-1] + scene_durations[-1]
        log_cb(f"Joined {total_scenes} scenes -> total timeline {total_main_duration:.2f}s")

        # 4. Generate Thai-ready SRT & ASS Subtitles
        progress_cb(70.0, "Generating Thai SRT & ASS subtitles...", total_scenes, total_scenes)
        cues: List[SubtitleCue] = []
        for idx, (sc, start_t, dur) in enumerate(zip(scenes, scene_starts, scene_durations)):
            caption_txt = (sc.subtitle_text or sc.narration_text or "").strip()
            if caption_txt:
                cues.append(
                    SubtitleCue(
                        index=idx + 1,
                        start_sec=start_t,
                        end_sec=start_t + dur,
                        text=caption_txt,
                    )
                )

        srt_path: Optional[Path] = None
        ass_path: Optional[Path] = None
        if cues:
            srt_path, ass_path = build_subtitle_files(
                cues=cues,
                output_dir=output_dir,
                base_name=video_id,
                width=width,
                height=height,
                aspect_ratio=aspect_ratio,
                style_name=subtitle_style,
                subtitle_config=subtitle_config,
            )
            log_cb(f"Generated subtitles: {srt_path.name} & {ass_path.name}")

        # 5. Pro 3-Track Audio Mixing (Voice + SFX + BGM + Auto-Ducking + -14 LUFS)
        progress_cb(78.0, "Mixing 3-track audio with Auto-Ducking & -14 LUFS...", total_scenes, total_scenes)
        audio_items = [
            AudioSceneItem(
                start_sec=start_t,
                duration_sec=dur,
                voice_path=sc.voice_audio_path,
                sfx_path=sc.sfx_audio_path,
                sfx_volume_db=sc.sfx_volume_db,
            )
            for sc, start_t, dur in zip(scenes, scene_starts, scene_durations)
        ]
        mixed_audio = tmp_dir / "mixed_audio.m4a"
        mix_timeline_audio(
            scene_items=audio_items,
            total_duration=total_main_duration,
            output_audio_path=mixed_audio,
            bgm_path=bgm_path,
            audio_config=audio_config,
            log_cb=log_cb,
        )

        # 6. Composite Final Main Video (ASS Burn-in + Watermark Overlay + Audio Mux)
        progress_cb(86.0, "Compositing subtitles, watermark & final encode...", total_scenes, total_scenes)
        burn_in = bool((subtitle_config or {}).get("burn_in", True)) and subtitle_style != "none" and ass_path is not None
        has_watermark = bool(watermark_path and Path(watermark_path).exists())

        main_muxed = tmp_dir / "main_muxed.mp4"
        cmd: List[str] = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(joined_video),
            "-i",
            str(mixed_audio),
        ]

        if has_watermark:
            cmd += ["-i", str(Path(watermark_path).resolve())]

        filter_chain: List[str] = []
        v_cur = "[0:v]"
        if burn_in and ass_path:
            escaped_ass = escape_ffmpeg_filter_path(ass_path)
            filter_chain.append(f"{v_cur}ass='{escaped_ass}'[vsub]")
            v_cur = "[vsub]"
            log_cb(f"Burning in Thai ASS subtitles ({subtitle_style})")

        if has_watermark:
            wm_cfg = watermark_config or {}
            wm_pos = str(wm_cfg.get("position", "top_right"))
            wm_opacity = max(0.05, min(1.0, float(wm_cfg.get("opacity", 0.75))))
            wm_scale_pct = max(3, min(40, int(wm_cfg.get("scale_percent", 12))))
            wm_margin = max(0, int(wm_cfg.get("margin", 28)))
            wm_w = max(24, int(round(width * wm_scale_pct / 100.0)))
            overlay_xy = _watermark_overlay_expr(wm_pos, wm_margin)
            filter_chain.append(
                f"[2:v]scale={wm_w}:-1,format=rgba,colorchannelmixer=aa={wm_opacity:.2f}[wm]"
            )
            filter_chain.append(f"{v_cur}[wm]overlay={overlay_xy}[vout]")
            v_cur = "[vout]"
            log_cb(f"Applying watermark overlay ({wm_pos}, {int(wm_opacity * 100)}%)")

        if filter_chain:
            cmd += [
                "-filter_complex",
                ";".join(filter_chain),
                "-map",
                v_cur,
                "-map",
                "1:a:0",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "20",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
                "-shortest",
                str(main_muxed),
            ]
        else:
            cmd += [
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-c:v",
                "copy",
                "-c:a",
                "copy",
                "-movflags",
                "+faststart",
                "-shortest",
                str(main_muxed),
            ]

        _run_ffmpeg(cmd, is_cancelled=is_cancelled)

        # 7. Optional Intro / Outro Concatenation
        final_video = output_dir / f"{video_id}.mp4"
        parts_to_concat: List[Path] = []
        if intro_path and Path(intro_path).exists():
            log_cb("Normalizing Intro clip...")
            intro_norm = tmp_dir / "intro_norm.mp4"
            _normalize_wrapper_clip(ffmpeg_bin, Path(intro_path), intro_norm, width, height, fps, is_cancelled)
            parts_to_concat.append(intro_norm)

        parts_to_concat.append(main_muxed)

        if outro_path and Path(outro_path).exists():
            log_cb("Normalizing Outro clip...")
            outro_norm = tmp_dir / "outro_norm.mp4"
            _normalize_wrapper_clip(ffmpeg_bin, Path(outro_path), outro_norm, width, height, fps, is_cancelled)
            parts_to_concat.append(outro_norm)

        if len(parts_to_concat) == 1:
            shutil.copy2(main_muxed, final_video)
        else:
            progress_cb(93.0, "Concatenating Intro / Outro...", total_scenes, total_scenes)
            concat_file = tmp_dir / "final_concat.txt"
            concat_file.write_text(
                "\n".join(f"file '{p.resolve().as_posix()}'" for p in parts_to_concat),
                encoding="utf-8",
            )
            _run_ffmpeg(
                [
                    ffmpeg_bin,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_file),
                    "-c:v",
                    "libx264",
                    "-preset",
                    "veryfast",
                    "-crf",
                    "20",
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "aac",
                    "-b:a",
                    "192k",
                    "-movflags",
                    "+faststart",
                    str(final_video),
                ],
                is_cancelled=is_cancelled,
            )

    # 8. Probe final MP4 & Generate Provenance Manifest
    progress_cb(97.0, "Verifying MP4 via ffprobe & writing Provenance Manifest...", total_scenes, total_scenes)
    probe_data = probe_media(final_video)
    final_duration = float((probe_data.get("format") or {}).get("duration") or total_main_duration)
    v_stream = next((s for s in probe_data.get("streams", []) if s.get("codec_type") == "video"), {})
    actual_w = int(v_stream.get("width") or width)
    actual_h = int(v_stream.get("height") or height)
    file_size = final_video.stat().st_size

    scenes_meta = [
        {
            "scene_order": sc.scene_order,
            "title": sc.title,
            "visual_type": sc.visual_type,
            "motion_effect": sc.motion_effect,
            "ai_video_adapter": sc.ai_video_adapter,
            "visual_prompt": sc.visual_prompt,
            "voice_provenance": sc.voice_provenance,
        }
        for sc in scenes
    ]
    prov_json, prov_txt, manifest = build_provenance_manifest(
        video_id=video_id,
        project_id=project_id,
        title=title,
        video_path=final_video,
        duration_sec=final_duration,
        aspect_ratio=aspect_ratio,
        width=actual_w,
        height=actual_h,
        scenes_meta=scenes_meta,
        bgm_metadata=bgm_metadata,
        output_dir=output_dir,
    )

    progress_cb(100.0, "Render completed.", total_scenes, total_scenes)
    log_cb(f"Render complete: {final_video.name} ({actual_w}x{actual_h}, {final_duration:.2f}s, {file_size:,} bytes)")

    return AssemblyResult(
        video_path=final_video,
        srt_path=srt_path,
        ass_path=ass_path,
        provenance_json_path=prov_json,
        provenance_txt_path=prov_txt,
        provenance_manifest=manifest,
        width=actual_w,
        height=actual_h,
        duration_sec=final_duration,
        file_size_bytes=file_size,
    )
