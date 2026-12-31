"""Check a finished short and save a contact sheet of its frames.

Usage: python check.py SHORT.mp4
Exits with code 1 when something is wrong. Warnings do not fail the check.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

from media import Clip, cli, contact_sheet, ffmpeg, probe, run

MAX_SECONDS = 180


def stream_lengths(path: Path) -> dict[str, float]:
    out = run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_type,duration", "-of", "json", path]).stdout
    return {s["codec_type"]: float(s.get("duration", 0)) for s in json.loads(out)["streams"]}


def examine(clip: Clip) -> tuple[list[str], list[str], list[str]]:
    """Returns facts, warnings and errors."""
    facts, warnings, errors = [f"{clip.width}x{clip.height}, {clip.duration:.1f} s, {clip.fps:g} fps"], [], []
    if abs(clip.width / clip.height - 9 / 16) > 0.01:
        errors.append(f"not 9:16: {clip.width}x{clip.height}")
    if clip.duration > MAX_SECONDS:
        warnings.append(f"longer than {MAX_SECONDS} s; YouTube will not treat it as a Short")
    if not clip.has_audio:
        errors.append("no sound track")
    else:
        lengths = stream_lengths(clip.path)
        if abs(lengths.get("video", 0) - lengths.get("audio", 0)) > 0.1:
            errors.append(f"picture ({lengths.get('video')} s) and sound ({lengths.get('audio')} s) differ in length")
        log = ffmpeg(
            "-i", clip.path, "-vn", "-af", "silencedetect=n=-45dB:d=1,ebur128=peak=true", "-f", "null", "-",
            loglevel="info",
        ).stderr
        summary = log[log.rindex("Summary:"):]
        loudness = float(re.search(r"I:\s+(-?[\d.]+|-inf) LUFS", summary).group(1))
        peak = float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1))
        facts.append(f"loudness {loudness:.1f} LUFS (target -14), peak {peak:.1f} dBFS")
        if loudness < -60:
            warnings.append("the short is silent")
        elif abs(loudness + 14) > 2:
            warnings.append("loudness is far from the target")
        if peak > -0.5:
            warnings.append("sound may distort")
        if loudness >= -60:
            for end, length in re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", log):
                warnings.append(f"silence of {float(length):.1f} s before {float(end):.1f} s")
    log = ffmpeg("-i", clip.path, "-an", "-vf", "blackdetect=d=0.2:pix_th=0.06", "-f", "null", "-", loglevel="info").stderr
    for start, end in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log):
        warnings.append(f"black picture from {float(start):.1f} to {float(end):.1f} s")
    return facts, warnings, errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("video", type=Path)
    args = parser.parse_args()
    clip = probe(args.video)
    facts, warnings, errors = examine(clip)
    sheet = contact_sheet(clip, clip.path.with_suffix(".frames.jpg"), columns=6, rows=2, cell_height=640)
    for line in facts:
        print(line)
    for line in warnings:
        print(f"WARNING: {line}")
    for line in errors:
        print(f"PROBLEM: {line}")
    print(f"frames: {sheet}")
    if errors:
        sys.exit(1)
    print("OK")


if __name__ == "__main__":
    cli(main)
