"""Draft edit.json: cut the silence, keep the speech, add a small zoom change on every cut.

Usage: python autocut.py CLIP [CLIP...] --out FOLDER
Uses FOLDER/*.words.json from transcribe.py when present. The draft is meant to be edited afterwards.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from media import Clip, EditorError, cli, find_clips, probe
from speech import Range, speech_ranges

FPS = 30
PUNCH_ZOOMS = (1.0, 1.15)


def split_long(ranges: list[Range], words: list[dict], max_shot: float, fps: int = FPS) -> list[Range]:
    """Cut long shots into shorter ones, between words when they are known."""
    result: list[Range] = []
    for start, end in ranges:
        while end - start > max_shot * 1.3:
            options = [w["start"] for w in words if start + max_shot * 0.5 <= w["start"] <= start + max_shot]
            target = max(options) if options else start + max_shot
            # Whole frames only, so picture and sound stay continuous across the cut.
            cut = round(start + round((target - start) * fps) / fps, 4)
            result.append((start, cut))
            start = cut
        result.append((start, end))
    return result


def load_project_words(folder: Path) -> dict[Path, tuple[str, list[dict]]]:
    found = {}
    for path in sorted(folder.glob("*.words.json")):
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        found[Path(data["source"]).resolve()] = (path.name, data["words"])
    return found


def draft(clips: list[Clip], words: dict, min_silence: float, pad: float, max_shot: float, threshold: float | None) -> dict:
    segments, used_words = [], []
    for clip in clips:
        name, clip_words = words.get(clip.path, (None, []))
        if name:
            used_words.append(name)
        ranges = speech_ranges(clip.path, clip.duration, min_silence, pad, threshold) if clip.has_audio else []
        for start, end in split_long(ranges or [(0.0, clip.duration)], clip_words, max_shot):
            segments.append({
                "src": str(clip.path), "start": start, "end": end, "fit": "crop", "focus": [0.5, 0.5],
                "zoom": PUNCH_ZOOMS[len(segments) % len(PUNCH_ZOOMS)],
            })
    plan = {"output": "short.mp4", "fps": FPS, "segments": segments}
    if used_words:
        plan["captions"] = {"words": used_words}
    return plan


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="+", help="video files or folders, in the order they should appear")
    parser.add_argument("--out", required=True, type=Path, help="project folder")
    parser.add_argument("--min-silence", type=float, default=0.35, help="pauses longer than this are cut (seconds)")
    parser.add_argument("--pad", type=float, default=0.08, help="time kept around speech (seconds)")
    parser.add_argument("--max-shot", type=float, default=3.5, help="longest shot before a zoom change (seconds)")
    parser.add_argument("--threshold", type=float, help="speech level in dB, e.g. -35 (default: measured)")
    parser.add_argument("--force", action="store_true", help="replace an existing edit.json")
    args = parser.parse_args()
    target = args.out / "edit.json"
    if target.exists() and not args.force:
        raise EditorError(f"{target} already exists. Use --force to replace it.")
    args.out.mkdir(parents=True, exist_ok=True)
    clips = [probe(p) for p in find_clips(args.clips)]
    plan = draft(clips, load_project_words(args.out), args.min_silence, args.pad, args.max_shot, args.threshold)
    target.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    before = sum(c.duration for c in clips)
    after = sum(s["end"] - s["start"] for s in plan["segments"])
    print(f"{len(plan['segments'])} segments, {before:.1f} s -> {after:.1f} s: {target}")
    if "captions" not in plan:
        print("No words found in the project folder, so no captions. Run transcribe.py first if there is speech.")


if __name__ == "__main__":
    cli(main)
