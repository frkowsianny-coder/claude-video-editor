"""Shared FFmpeg helpers: running tools, probing clips, escaping filter values."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".mts", ".ts", ".3gp"}
HDR_TRANSFERS = {"arib-std-b67", "smpte2084"}
MIN_FFMPEG = 8


class EditorError(Exception):
    """A problem the user can fix. Shown as one line, without a traceback."""


@dataclass(frozen=True)
class Clip:
    path: Path
    duration: float
    width: int
    height: int
    fps: float
    has_audio: bool
    is_hdr: bool


def run(args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
    """Run a tool and raise EditorError with the end of its log if it fails."""
    args = [str(a) for a in args]
    if shutil.which(args[0]) is None:
        raise EditorError(f"{args[0]} not found. Install FFmpeg {MIN_FFMPEG} or newer and reopen the terminal.")
    result = subprocess.run(
        args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL
    )
    if result.returncode != 0:
        tail = "\n".join(result.stderr.strip().splitlines()[-12:])
        raise EditorError(f"{args[0]} failed:\n{tail}")
    return result


def ffmpeg(*args, cwd: Path | None = None, loglevel: str = "error") -> subprocess.CompletedProcess:
    return run(["ffmpeg", "-hide_banner", "-nostats", "-loglevel", loglevel, "-y", *args], cwd=cwd)


def check_ffmpeg(*filters: str) -> None:
    """Make sure FFmpeg is new enough and was built with the filters this script needs."""
    first_line = run(["ffmpeg", "-version"]).stdout.splitlines()[0]
    match = re.search(r"version n?(\d+)\.", first_line)
    # Nightly builds have no release number; let those through.
    if match and int(match.group(1)) < MIN_FFMPEG:
        raise EditorError(f"FFmpeg {MIN_FFMPEG} or newer is required, found: {first_line}")
    available = {line.split()[1] for line in run(["ffmpeg", "-hide_banner", "-filters"]).stdout.splitlines() if len(line.split()) > 2}
    missing = [name for name in filters if name not in available]
    if missing:
        raise EditorError(f"This FFmpeg was built without: {', '.join(missing)}. Install a full build of FFmpeg.")


def probe(path: str | Path) -> Clip:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise EditorError(f"File not found: {path}")
    out = run(["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", path]).stdout
    data = json.loads(out)
    streams = data.get("streams", [])
    video = next(
        (s for s in streams if s["codec_type"] == "video" and not s.get("disposition", {}).get("attached_pic")), None
    )
    if video is None:
        raise EditorError(f"No video in file: {path.name}")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    if duration <= 0:
        raise EditorError(f"Cannot read the length of {path.name}. Is it a video?")
    width, height = video["width"], video["height"]
    rotation = next((int(d["rotation"]) for d in video.get("side_data_list", []) if "rotation" in d), 0)
    if abs(rotation) % 180 == 90:
        width, height = height, width
    num, _, den = video.get("avg_frame_rate", "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return Clip(
        path=path,
        duration=duration,
        width=width,
        height=height,
        fps=round(fps, 3),
        has_audio=any(s["codec_type"] == "audio" for s in streams),
        is_hdr=video.get("color_transfer") in HDR_TRANSFERS,
    )


def audio_duration(path: str | Path) -> float:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise EditorError(f"File not found: {path}")
    out = run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries", "stream=index:format=duration",
         "-of", "json", path]
    ).stdout
    data = json.loads(out)
    if not data.get("streams"):
        raise EditorError(f"No audio in file: {path.name}")
    return float(data["format"].get("duration", 0))


def find_clips(inputs: list[str]) -> list[Path]:
    """Expand folders into the video files they contain, in name order."""
    found: list[Path] = []
    for item in inputs:
        path = Path(item).expanduser().resolve()
        if path.is_dir():
            found += sorted(p for p in path.iterdir() if p.suffix.lower() in VIDEO_EXTENSIONS)
        elif path.is_file():
            found.append(path)
        else:
            raise EditorError(f"File not found: {path}")
    if not found:
        raise EditorError("No video files found.")
    return found


def escape_filter(value: str | Path) -> str:
    """Escape a value for use inside an FFmpeg filtergraph (option level, then graph level)."""
    text = str(value).replace("\\", "/") if isinstance(value, Path) else str(value)
    option_level = re.sub(r"([\\':])", r"\\\1", text)
    return re.sub(r"([\\'\[\],;])", r"\\\1", option_level)


def contact_sheet(clip: Clip, target: Path, columns: int = 4, rows: int = 3, cell_height: int = 360) -> Path:
    """Save evenly spaced frames as one image so the footage can be looked at."""
    count = columns * rows
    rate = count / clip.duration
    ffmpeg(
        "-i", clip.path,
        "-vf", f"fps={rate:.6f}:round=up,scale=-2:{cell_height},setsar=1,tile={columns}x{rows}:padding=6",
        "-frames:v", "1", "-update", "1", target,
    )
    return target


def cli(main) -> None:
    """Run a command-line entry point with readable errors and UTF-8 output."""
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except EditorError as error:
        print(f"ERROR: {error}", file=sys.stderr)
        sys.exit(1)
