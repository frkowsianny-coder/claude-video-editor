"""Find where somebody is speaking, using loudness relative to the clip's own noise."""
from __future__ import annotations

import math
import subprocess
from array import array
from operator import mul
from pathlib import Path

from media import EditorError

SAMPLE_RATE = 16000
FRAME = 320  # 20 ms
FRAME_SECONDS = FRAME / SAMPLE_RATE
SILENT_DB = -90.0

Range = tuple[float, float]


def loudness_curve(path: Path) -> list[float]:
    """Loudness in dBFS for every 20 ms of the clip."""
    process = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", str(SAMPLE_RATE),
         "-f", "s16le", "-"],
        capture_output=True, stdin=subprocess.DEVNULL,
    )
    if process.returncode != 0:
        raise EditorError(f"Cannot read audio from {path.name}: {process.stderr.decode('utf-8', 'replace').strip()}")
    samples = array("h")
    samples.frombytes(process.stdout[: len(process.stdout) // 2 * 2])
    curve = []
    for i in range(0, len(samples) - FRAME + 1, FRAME):
        chunk = samples[i : i + FRAME]
        power = sum(map(mul, chunk, chunk)) / FRAME / 32768**2
        curve.append(max(SILENT_DB, 10 * math.log10(power)) if power else SILENT_DB)
    return curve


def pick_threshold(curve: list[float]) -> float | None:
    """Level that separates speech from background, or None when there are no clear pauses."""
    if not curve:
        return None
    ordered = sorted(curve)
    background = ordered[int(len(ordered) * 0.10)]
    speech = ordered[int(len(ordered) * 0.95)]
    if speech - background < 10:
        return None
    return max(background + 0.35 * (speech - background), speech - 35)


def ranges_above(curve: list[float], threshold: float, min_silence: float, min_speech: float = 0.1) -> list[Range]:
    """Stretches louder than the threshold, joined across pauses shorter than min_silence."""
    ranges: list[list[float]] = []
    for i, level in enumerate(curve):
        if level < threshold:
            continue
        start, end = i * FRAME_SECONDS, (i + 1) * FRAME_SECONDS
        if ranges and start - ranges[-1][1] < min_silence:
            ranges[-1][1] = end
        else:
            ranges.append([start, end])
    return [(s, e) for s, e in ranges if e - s >= min_speech]


def pad_ranges(ranges: list[Range], pad: float, duration: float) -> list[Range]:
    """Add breathing room around each range without letting neighbours overlap."""
    padded: list[Range] = []
    for i, (start, end) in enumerate(ranges):
        before = ranges[i - 1][1] if i else 0.0
        after = ranges[i + 1][0] if i + 1 < len(ranges) else duration
        left = max(start - pad, (before + start) / 2 if i else 0.0)
        right = min(end + pad, (end + after) / 2 if i + 1 < len(ranges) else duration)
        padded.append((round(left, 3), round(right, 3)))
    return padded


def speech_ranges(
    path: Path, duration: float, min_silence: float = 0.35, pad: float = 0.08, threshold: float | None = None
) -> list[Range]:
    """Spoken parts of the clip. The whole clip when no pauses can be told apart."""
    curve = loudness_curve(path)
    level = pick_threshold(curve) if threshold is None else threshold
    if level is None:
        silent = not curve or max(curve) < -60
        return [] if silent else [(0.0, duration)]
    return pad_ranges(ranges_above(curve, level, min_silence), pad, duration)
