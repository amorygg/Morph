"""Video & Audio tools powered by FFmpeg (+ optional faster-whisper speech-to-text)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

from morph.capabilities import find_binary, has_python_module
from morph.tools.base import JobContext, ToolError, ToolOption, ToolResult, ToolSpec


def _require_ffmpeg() -> str:
    exe = find_binary("ffmpeg")
    if not exe:
        raise ToolError(
            "FFmpeg is required for video and audio tools.",
            "Install FFmpeg with: winget install Gyan.FFmpeg (then restart Morph).",
        )
    return exe


def _probe_duration(path: Path, ctx: JobContext) -> float:
    ffprobe = find_binary("ffprobe")
    if not ffprobe:
        return 0.0
    code, out, _ = ctx.run_subprocess(
        [ffprobe, "-v", "quiet", "-print_format", "json", "-show_format", str(path)]
    )
    if code == 0 and out:
        try:
            return float(json.loads(out).get("format", {}).get("duration", 0) or 0)
        except Exception:
            pass
    return 0.0


def _run_ffmpeg_progress(cmd: List[str], total_dur: float, ctx: JobContext, label: str) -> None:
    time_re = re.compile(r"time=(\d+):(\d+):(\d+(?:\.\d+)?)")

    def _on_line(line: str) -> None:
        if total_dur > 0:
            m = time_re.search(line)
            if m:
                sec = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
                pct = min(96, max(5, int((sec / total_dur) * 95)))
                ctx.progress(pct, f"{label} ({pct}%)")

    code, _, err = ctx.run_subprocess(cmd, line_callback=_on_line)
    if code != 0:
        raise ToolError(f"{label} failed.", err[-350:])


def handle_video_convert(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    fmt = str(opts.get("target_format", "mp4")).lower().lstrip(".")
    out = ctx.work_dir / f"{src.stem}.{fmt}"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src)]
    if fmt == "webm":
        cmd += ["-c:v", "libvpx-vp9", "-crf", "32", "-b:v", "0", "-c:a", "libopus"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "medium", "-crf", "23", "-c:a", "aac", "-movflags", "+faststart"]
    cmd.append(str(out))
    _run_ffmpeg_progress(cmd, dur, ctx, f"Converting to {fmt.upper()}")
    return ToolResult(output_paths=[out], summary=f"Converted video to {fmt.upper()}.")


def handle_mp4_to_mp3(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Dedicated fast batch MP4 (and video) to MP3 converter with bitrate and optional trim."""
    ffmpeg = _require_ffmpeg()
    bitrate = str(opts.get("bitrate", "192k"))
    start = str(opts.get("start", "")).strip()
    end = str(opts.get("end", "")).strip()
    outputs: List[Path] = []

    for idx, src in enumerate(files):
        dur = _probe_duration(src, ctx)
        out = ctx.work_dir / f"{src.stem}.mp3"
        cmd = [ffmpeg, "-y"]
        if start:
            cmd += ["-ss", start]
        cmd += ["-i", str(src)]
        if end:
            cmd += ["-to", end]
        cmd += ["-vn", "-c:a", "libmp3lame", "-b:a", bitrate, "-id3v2_version", "3", str(out)]
        label = f"Converting {src.name} to MP3 ({idx + 1}/{len(files)})"
        _run_ffmpeg_progress(cmd, dur, ctx, label)
        outputs.append(out)

    return ToolResult(
        output_paths=outputs,
        summary=f"Converted {len(outputs)} video file(s) to MP3 ({bitrate}).",
    )


def handle_video_to_audio(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    fmt = str(opts.get("format", "mp3")).lower()
    bitrate = str(opts.get("bitrate", "192k"))
    out = ctx.work_dir / f"{src.stem}.{fmt}"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src), "-vn"]
    if fmt == "wav":
        cmd += ["-c:a", "pcm_s16le"]
    elif fmt == "m4a":
        cmd += ["-c:a", "aac", "-b:a", bitrate]
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", bitrate]
    cmd.append(str(out))
    _run_ffmpeg_progress(cmd, dur, ctx, f"Extracting {fmt.upper()} audio")
    return ToolResult(output_paths=[out], summary=f"Extracted audio track as {fmt.upper()}.")


def handle_video_to_gif(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    fps = int(opts.get("fps", 12) or 12)
    width = int(opts.get("width", 480) or 480)
    out = ctx.work_dir / f"{src.stem}.gif"
    dur = _probe_duration(src, ctx)
    vf = f"fps={fps},scale={width}:-1:flags=lanczos,split[s0][s1];[s0]palettegen[p];[s1][p]paletteuse"
    cmd = [ffmpeg, "-y", "-i", str(src), "-vf", vf, str(out)]
    _run_ffmpeg_progress(cmd, dur, ctx, "Creating palette-optimized GIF")
    return ToolResult(output_paths=[out], summary=f"Created GIF ({width}px wide, {fps} fps).")


def handle_audio_convert(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    fmt = str(opts.get("target_format", "mp3")).lower()
    bitrate = str(opts.get("bitrate", "192k"))
    out = ctx.work_dir / f"{src.stem}.{fmt}"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src)]
    if fmt == "wav":
        cmd += ["-c:a", "pcm_s16le"]
    elif fmt == "flac":
        cmd += ["-c:a", "flac"]
    elif fmt == "m4a":
        cmd += ["-c:a", "aac", "-b:a", bitrate]
    elif fmt == "ogg":
        cmd += ["-c:a", "libvorbis", "-b:a", bitrate]
    else:
        cmd += ["-c:a", "libmp3lame", "-b:a", bitrate]
    cmd.append(str(out))
    _run_ffmpeg_progress(cmd, dur, ctx, f"Converting audio to {fmt.upper()}")
    return ToolResult(output_paths=[out], summary=f"Converted audio to {fmt.upper()}.")


def handle_video_compress(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Compress video via CRF quality preset OR 2-pass target MB (8 MB / 25 MB / 50 MB / custom)."""
    ffmpeg = _require_ffmpeg()
    src = files[0]
    mode = str(opts.get("mode", "balanced"))
    custom_mb = float(opts.get("target_mb", 25) or 25)
    out = ctx.work_dir / f"{src.stem}_compressed.mp4"
    dur = _probe_duration(src, ctx)

    target_map = {"target_8": 7.6, "target_25": 24.2, "target_50": 48.5, "target_custom": max(1.0, custom_mb * 0.96)}
    if mode in target_map and dur > 0:
        target_mb = target_map[mode]
        total_kbps = int((target_mb * 8192) / dur)
        audio_kbps = 96 if total_kbps < 600 else 128
        video_kbps = max(120, total_kbps - audio_kbps)
        passlog = str(ctx.work_dir / "ff2pass")
        null_out = "NUL" if str(Path.cwd()).find(":\\") != -1 else "/dev/null"
        ctx.progress(10, f"Pass 1/2 targeting ~{target_mb:.1f} MB...")
        cmd1 = [
            ffmpeg, "-y", "-i", str(src), "-c:v", "libx264", "-b:v", f"{video_kbps}k",
            "-pass", "1", "-passlogfile", passlog, "-an", "-f", "mp4", null_out,
        ]
        _run_ffmpeg_progress(cmd1, dur, ctx, "Pass 1/2")
        cmd2 = [
            ffmpeg, "-y", "-i", str(src), "-c:v", "libx264", "-b:v", f"{video_kbps}k",
            "-pass", "2", "-passlogfile", passlog, "-c:a", "aac", "-b:a", f"{audio_kbps}k",
            "-movflags", "+faststart", str(out),
        ]
        _run_ffmpeg_progress(cmd2, dur, ctx, "Pass 2/2")
        return ToolResult(output_paths=[out], summary=f"2-pass compressed video targeting {target_mb:.1f} MB.")

    crf = "30" if mode == "small" else "26"
    cmd = [
        ffmpeg, "-y", "-i", str(src), "-c:v", "libx264", "-preset", "medium", "-crf", crf,
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out),
    ]
    _run_ffmpeg_progress(cmd, dur, ctx, "Compressing video")
    return ToolResult(output_paths=[out], summary=f"Compressed video (CRF {crf}).")


def handle_audio_compress(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    bitrate = str(opts.get("bitrate", "96k"))
    out = ctx.work_dir / f"{src.stem}_compressed.mp3"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src), "-c:a", "libmp3lame", "-b:a", bitrate, str(out)]
    _run_ffmpeg_progress(cmd, dur, ctx, "Compressing audio")
    return ToolResult(output_paths=[out], summary=f"Compressed audio to {bitrate} MP3.")


def handle_media_trim_merge(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    if len(files) >= 2:
        # Concatenate multiple clips
        concat_list = ctx.work_dir / "concat.txt"
        concat_list.write_text(
            "\n".join(f"file '{str(f.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'" for f in files),
            encoding="utf-8",
        )
        out = ctx.work_dir / f"merged{files[0].suffix}"
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(out)]
        _run_ffmpeg_progress(cmd, 0, ctx, "Merging clips")
        return ToolResult(output_paths=[out], summary=f"Merged {len(files)} media files.")

    src = files[0]
    start = str(opts.get("start", "00:00:00")).strip() or "00:00:00"
    end = str(opts.get("end", "")).strip()
    out = ctx.work_dir / f"{src.stem}_trimmed{src.suffix}"
    cmd = [ffmpeg, "-y", "-ss", start, "-i", str(src)]
    if end:
        cmd += ["-to", end]
    cmd += ["-c", "copy", str(out)]
    _run_ffmpeg_progress(cmd, 0, ctx, "Trimming clip")
    return ToolResult(output_paths=[out], summary=f"Trimmed media from {start}" + (f" to {end}." if end else "."))


def handle_video_resize_rotate(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    src = files[0]
    resolution = str(opts.get("resolution", "keep"))
    rotate = str(opts.get("rotate", "0"))
    filters: List[str] = []
    if rotate == "90":
        filters.append("transpose=1")
    elif rotate == "180":
        filters.append("transpose=2,transpose=2")
    elif rotate == "270":
        filters.append("transpose=2")
    if resolution != "keep":
        h = int(resolution)
        filters.append(f"scale=-2:{h}")

    if not filters:
        raise ToolError("Choose a resolution or rotation.", "Select a target height or rotation angle.")

    out = ctx.work_dir / f"{src.stem}_edited.mp4"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src), "-vf", ",".join(filters), "-c:v", "libx264", "-crf", "23", "-c:a", "copy", str(out)]
    _run_ffmpeg_progress(cmd, dur, ctx, "Resizing/rotating video")
    return ToolResult(output_paths=[out], summary="Updated video dimensions/orientation.")


def handle_video_subtitles(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    ffmpeg = _require_ffmpeg()
    video = next((f for f in files if f.suffix.lower() not in (".srt", ".vtt", ".ass")), None)
    sub = next((f for f in files if f.suffix.lower() in (".srt", ".vtt", ".ass")), None)
    if not video or not sub:
        raise ToolError("Drop both a video file and a subtitle file (.srt or .vtt).")

    burn = bool(opts.get("burn_in", False))
    dur = _probe_duration(video, ctx)
    if burn:
        out = ctx.work_dir / f"{video.stem}_subbed.mp4"
        sub_local = ctx.work_dir / sub.name
        sub_local.write_bytes(sub.read_bytes())
        cmd = [ffmpeg, "-y", "-i", str(video), "-vf", f"subtitles={sub_local.name}", "-c:a", "copy", str(out)]
        code, _, err = ctx.run_subprocess(cmd, cwd=ctx.work_dir)
        if code != 0:
            raise ToolError("Burning subtitles failed.", err[-300:])
        return ToolResult(output_paths=[out], summary="Burned subtitles into video.")
    else:
        out = ctx.work_dir / f"{video.stem}_subbed.mkv"
        cmd = [ffmpeg, "-y", "-i", str(video), "-i", str(sub), "-c", "copy", str(out)]
        _run_ffmpeg_progress(cmd, dur, ctx, "Attaching subtitle track")
        return ToolResult(output_paths=[out], summary="Attached soft subtitle track into MKV.")


def handle_audio_enhance(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Normalize loudness (EBU R128 loudnorm) and/or trim dead silence from recordings."""
    ffmpeg = _require_ffmpeg()
    src = files[0]
    normalize = bool(opts.get("normalize", True))
    trim_silence = bool(opts.get("trim_silence", False))
    filters: List[str] = []
    if normalize:
        filters.append("loudnorm=I=-16:TP=-1.5:LRA=11")
    if trim_silence:
        filters.append("silenceremove=stop_periods=-1:stop_duration=1.2:stop_threshold=-42dB")
    if not filters:
        raise ToolError("Enable at least loudness normalization or silence trimming.")

    out = ctx.work_dir / f"{src.stem}_enhanced.mp3"
    dur = _probe_duration(src, ctx)
    cmd = [ffmpeg, "-y", "-i", str(src), "-af", ",".join(filters), "-c:a", "libmp3lame", "-b:a", "192k", str(out)]
    _run_ffmpeg_progress(cmd, dur, ctx, "Enhancing audio")
    return ToolResult(output_paths=[out], summary="Applied audio enhancement filters.")


def handle_video_frames(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    """Grab a frame at a specific timestamp or generate a thumbnail contact sheet grid."""
    ffmpeg = _require_ffmpeg()
    src = files[0]
    mode = str(opts.get("mode", "contact_sheet"))
    timestamp = str(opts.get("timestamp", "00:00:05")).strip() or "00:00:05"

    if mode == "single":
        out = ctx.work_dir / f"{src.stem}_frame.png"
        cmd = [ffmpeg, "-y", "-ss", timestamp, "-i", str(src), "-frames:v", "1", str(out)]
        _run_ffmpeg_progress(cmd, 0, ctx, "Capturing frame")
        return ToolResult(output_paths=[out], summary=f"Captured frame at {timestamp}.")

    dur = max(1.0, _probe_duration(src, ctx))
    interval = max(0.5, dur / 12.0)
    out = ctx.work_dir / f"{src.stem}_contact_sheet.jpg"
    vf = f"fps=1/{interval:.3f},scale=360:-1,tile=4x3"
    cmd = [ffmpeg, "-y", "-i", str(src), "-frames:v", "1", "-vf", vf, str(out)]
    _run_ffmpeg_progress(cmd, dur, ctx, "Building contact sheet")
    return ToolResult(output_paths=[out], summary="Generated 4×3 video thumbnail contact sheet.")


def handle_speech_to_text(files: List[Path], opts: Dict[str, Any], ctx: JobContext) -> ToolResult:
    if not has_python_module("faster_whisper"):
        raise ToolError(
            "faster-whisper is not installed.",
            "Install optional speech-to-text with: pip install faster-whisper",
        )
    from faster_whisper import WhisperModel

    src = files[0]
    model_size = str(opts.get("model_size", "small"))
    out_fmt = str(opts.get("output_format", "txt"))
    ctx.progress(15, f"Loading faster-whisper ({model_size})...")
    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    ctx.progress(35, "Transcribing audio...")
    segments, info = model.transcribe(str(src))
    segs = list(segments)

    def _fmt_srt_time(s: float) -> str:
        ms = int((s - int(s)) * 1000)
        m, sec = divmod(int(s), 60)
        h, m = divmod(m, 60)
        return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"

    if out_fmt == "srt":
        lines = []
        for idx, seg in enumerate(segs, 1):
            lines.append(f"{idx}\n{_fmt_srt_time(seg.start)} --> {_fmt_srt_time(seg.end)}\n{seg.text.strip()}\n")
        content = "\n".join(lines)
        out = ctx.work_dir / f"{src.stem}.srt"
    else:
        content = "\n".join(seg.text.strip() for seg in segs)
        out = ctx.work_dir / f"{src.stem}_transcript.txt"

    out.write_text(content, encoding="utf-8")
    return ToolResult(
        output_paths=[out],
        summary=f"Transcribed ({info.language}, {len(segs)} segments).",
        preview_text=content[:6000],
    )


VIDEO_EXTS = (".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v")
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus")

TOOLS: List[ToolSpec] = [
    ToolSpec(
        id="video_convert",
        name="Video converter",
        group="Media",
        description="Convert between MP4, MOV, MKV, and WebM.",
        action_label="Convert video",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption("target_format", "Format", "select", default="mp4", choices=[{"value": "mp4", "label": "MP4"}, {"value": "mov", "label": "MOV"}, {"value": "mkv", "label": "MKV"}, {"value": "webm", "label": "WebM"}])
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_convert,
    ),
    ToolSpec(
        id="mp4_to_mp3",
        name="MP4 to MP3",
        group="Convert",
        description="Convert MP4 (or MOV/MKV/WebM) videos straight into MP3 audio, with batch support and optional trim.",
        action_label="Convert to MP3",
        accepted_exts=VIDEO_EXTS,
        min_files=1,
        max_files=0,
        options=[
            ToolOption(
                "bitrate",
                "Audio quality (bitrate)",
                "select",
                default="192k",
                choices=[
                    {"value": "128k", "label": "128 kbps (smaller file)"},
                    {"value": "192k", "label": "192 kbps (recommended)"},
                    {"value": "256k", "label": "256 kbps (high quality)"},
                    {"value": "320k", "label": "320 kbps (maximum)"},
                ],
            ),
            ToolOption("start", "Start time (optional)", "text", placeholder="HH:MM:SS"),
            ToolOption("end", "End time (optional)", "text", placeholder="HH:MM:SS"),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_mp4_to_mp3,
    ),
    ToolSpec(
        id="video_to_audio",
        name="Video to audio",
        group="Media",
        description="Extract the audio track from any video as MP3, WAV, or M4A.",
        action_label="Extract audio",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption("format", "Audio format", "select", default="mp3", choices=[{"value": "mp3", "label": "MP3"}, {"value": "wav", "label": "WAV"}, {"value": "m4a", "label": "M4A"}]),
            ToolOption("bitrate", "Bitrate", "select", default="192k", choices=[{"value": "128k", "label": "128 kbps"}, {"value": "192k", "label": "192 kbps"}, {"value": "320k", "label": "320 kbps"}]),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_to_audio,
    ),
    ToolSpec(
        id="video_to_gif",
        name="Video to GIF",
        group="Media",
        description="Convert a short video clip into a palette-optimized GIF.",
        action_label="Create GIF",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption("fps", "Frame rate (FPS)", "number", default=12, min_val=5, max_val=30),
            ToolOption("width", "Width (px)", "number", default=480, min_val=160, max_val=1080),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_to_gif,
    ),
    ToolSpec(
        id="audio_convert",
        name="Audio converter",
        group="Media",
        description="Convert between MP3, WAV, M4A, FLAC, and OGG.",
        action_label="Convert audio",
        accepted_exts=AUDIO_EXTS,
        options=[
            ToolOption("target_format", "Format", "select", default="mp3", choices=[{"value": "mp3", "label": "MP3"}, {"value": "wav", "label": "WAV"}, {"value": "m4a", "label": "M4A"}, {"value": "flac", "label": "FLAC"}, {"value": "ogg", "label": "OGG"}]),
            ToolOption("bitrate", "Bitrate", "select", default="192k", choices=[{"value": "128k", "label": "128 kbps"}, {"value": "192k", "label": "192 kbps"}, {"value": "320k", "label": "320 kbps"}]),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_audio_convert,
    ),
    ToolSpec(
        id="video_compress",
        name="Compress video",
        group="Compress",
        description="Shrink video by quality or 2-pass target size (8 MB, 25 MB, 50 MB, or custom).",
        action_label="Compress video",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption(
                "mode",
                "Compression preset",
                "select",
                default="balanced",
                choices=[
                    {"value": "balanced", "label": "Balanced quality (CRF 26)"},
                    {"value": "small", "label": "Smaller file (CRF 30)"},
                    {"value": "target_8", "label": "Fit under 8 MB (Discord)"},
                    {"value": "target_25", "label": "Fit under 25 MB (Email / Discord)"},
                    {"value": "target_50", "label": "Fit under 50 MB (WhatsApp)"},
                    {"value": "target_custom", "label": "Custom target size (MB)"},
                ],
            ),
            ToolOption("target_mb", "Custom target size (MB)", "number", default=20, min_val=1, max_val=2000, show_when={"mode": ["target_custom"]}),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_compress,
    ),
    ToolSpec(
        id="audio_compress",
        name="Compress audio",
        group="Compress",
        description="Shrink audio files cleanly by lowering bitrate.",
        action_label="Compress audio",
        accepted_exts=AUDIO_EXTS,
        options=[
            ToolOption("bitrate", "Target bitrate", "select", default="96k", choices=[{"value": "64k", "label": "64 kbps (voice)"}, {"value": "96k", "label": "96 kbps"}, {"value": "128k", "label": "128 kbps"}])
        ],
        required_binaries=("ffmpeg",),
        handler=handle_audio_compress,
    ),
    ToolSpec(
        id="media_trim_merge",
        name="Trim or merge media",
        group="Media",
        description="Cut a single clip by start/end timestamps, or drop 2+ clips to concatenate them.",
        action_label="Trim / Merge",
        accepted_exts=VIDEO_EXTS + AUDIO_EXTS,
        min_files=1,
        max_files=0,
        options=[
            ToolOption("start", "Start time (for 1 file)", "text", default="00:00:00", placeholder="HH:MM:SS"),
            ToolOption("end", "End time (optional)", "text", placeholder="HH:MM:SS"),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_media_trim_merge,
    ),
    ToolSpec(
        id="video_resize_rotate",
        name="Resize & rotate video",
        group="Media",
        description="Change video resolution (1080p / 720p / 480p) or rotate orientation.",
        action_label="Update video",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption("resolution", "Height", "select", default="720", choices=[{"value": "keep", "label": "Keep original"}, {"value": "1080", "label": "1080p"}, {"value": "720", "label": "720p"}, {"value": "480", "label": "480p"}]),
            ToolOption("rotate", "Rotation", "select", default="0", choices=[{"value": "0", "label": "None"}, {"value": "90", "label": "90° clockwise"}, {"value": "180", "label": "180°"}, {"value": "270", "label": "90° counter-clockwise"}]),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_resize_rotate,
    ),
    ToolSpec(
        id="video_subtitles",
        name="Add subtitles to video",
        group="Media",
        description="Drop a video plus an .srt/.vtt file to attach soft subtitles or burn them in.",
        action_label="Add subtitles",
        accepted_exts=VIDEO_EXTS + (".srt", ".vtt", ".ass"),
        min_files=2,
        max_files=2,
        options=[ToolOption("burn_in", "Burn subtitles permanently into video", "checkbox", default=False)],
        required_binaries=("ffmpeg",),
        handler=handle_video_subtitles,
    ),
    ToolSpec(
        id="audio_enhance",
        name="Audio loudness normalizer & silence trim",
        group="Media",
        description="Level quiet voice recordings (EBU R128) and optionally cut long silent pauses.",
        action_label="Enhance audio",
        accepted_exts=AUDIO_EXTS + VIDEO_EXTS,
        options=[
            ToolOption("normalize", "Normalize loudness (EBU R128)", "checkbox", default=True),
            ToolOption("trim_silence", "Trim dead silence (> 1.2s)", "checkbox", default=False),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_audio_enhance,
    ),
    ToolSpec(
        id="video_frames",
        name="Video frame grabber / Contact sheet",
        group="Media",
        description="Export a single clean frame at a timestamp or a 4×3 preview grid.",
        action_label="Extract frames",
        accepted_exts=VIDEO_EXTS,
        options=[
            ToolOption("mode", "Output", "select", default="contact_sheet", choices=[{"value": "contact_sheet", "label": "4×3 thumbnail contact sheet"}, {"value": "single", "label": "Single frame at timestamp"}]),
            ToolOption("timestamp", "Timestamp (single mode)", "text", default="00:00:05", placeholder="HH:MM:SS", show_when={"mode": ["single"]}),
        ],
        required_binaries=("ffmpeg",),
        handler=handle_video_frames,
    ),
    ToolSpec(
        id="speech_to_text",
        name="Speech to text (faster-whisper)",
        group="Media",
        description="Generate a plain transcript or .srt subtitle file locally on CPU.",
        action_label="Transcribe",
        accepted_exts=AUDIO_EXTS + VIDEO_EXTS,
        options=[
            ToolOption("model_size", "Model size", "select", default="small", choices=[{"value": "tiny", "label": "Tiny (fastest)"}, {"value": "base", "label": "Base"}, {"value": "small", "label": "Small (balanced)"}]),
            ToolOption("output_format", "Output format", "select", default="txt", choices=[{"value": "txt", "label": "Transcript (.txt)"}, {"value": "srt", "label": "Subtitles (.srt)"}]),
        ],
        required_python=("faster_whisper",),
        handler=handle_speech_to_text,
    ),
]
