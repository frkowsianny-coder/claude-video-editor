"""Turn speech into words with timings, using FFmpeg's built-in Whisper filter.

Usage: python transcribe.py CLIP [CLIP...] --out FOLDER [--lang pl]
Writes FOLDER/<clip name>.words.json for each clip. Nothing leaves the computer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import urllib.request
from pathlib import Path

from media import Clip, EditorError, check_ffmpeg, cli, escape_filter, ffmpeg, find_clips, probe
from speech import SAMPLE_RATE, Range, speech_ranges

MODEL_NAME = "ggml-small.bin"
MODEL_URL = f"https://huggingface.co/ggerganov/whisper.cpp/resolve/main/{MODEL_NAME}"
MODEL_SHA1 = "55356645c2b361a969dfd0ef2c5a50d530afd8d5"
MODEL_SIZE = "466 MB"

WINDOW = 30.0  # Whisper listens in 30-second windows
MAX_SPEECH = 28.0  # speech per window; the rest is padding
GAP = 0.2  # silence kept between spoken parts so words do not run together
SENTENCE_DRIFT = 0.5  # how far Whisper may misplace a word
MIN_WORD = 0.08


def model_dir() -> Path:
    return Path(os.environ.get("SHORTS_EDITOR_HOME", Path.home() / ".claude-video-editor")) / "models"


def download_model(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix(".part")
    print(f"Downloading {MODEL_NAME} ({MODEL_SIZE}) from huggingface.co ...", flush=True)
    digest = hashlib.sha1()
    try:
        with urllib.request.urlopen(MODEL_URL, timeout=60) as response, partial.open("wb") as file:
            while block := response.read(1 << 20):
                digest.update(block)
                file.write(block)
    except OSError as error:
        partial.unlink(missing_ok=True)
        raise EditorError(f"Model download failed: {error}") from error
    if digest.hexdigest() != MODEL_SHA1:
        partial.unlink()
        raise EditorError("The downloaded model is damaged. Try again.")
    partial.replace(target)


def plan_windows(ranges: list[Range]) -> list[list[tuple[float, float, float]]]:
    """Pack spoken ranges into 30 s windows. Each part is (offset in window, source start, source end)."""
    parts: list[Range] = []
    for start, end in ranges:
        while end - start > MAX_SPEECH:
            parts.append((start, start + MAX_SPEECH))
            start += MAX_SPEECH
        parts.append((start, end))
    windows: list[list[tuple[float, float, float]]] = []
    used = WINDOW
    for start, end in parts:
        if used + (end - start) > MAX_SPEECH:
            windows.append([])
            used = 0.0
        windows[-1].append((used, start, end))
        used += end - start + GAP
    return windows


def place_words(window: list[tuple[float, float, float]], words: list[dict]) -> list[dict]:
    """Move words from window time to clip time, each into the spoken part it belongs to.

    Whisper's word times drift by a few tenths of a second, so a word can land in the pause next to
    its part. A word that opens a sentence then belongs to the part after the pause, any other word
    to the part before it. Words far from all speech are Whisper inventing text over silence.
    """
    placed: list[dict] = []
    current = 0
    sentence_start = True
    for word in words:
        middle = (word["start"] + word["end"]) / 2
        while current + 1 < len(window):
            offset, source_start, source_end = window[current]
            part_end = offset + source_end - source_start
            next_offset = window[current + 1][0]
            tolerance = SENTENCE_DRIFT if sentence_start and placed else 0.0
            if middle < (next_offset - tolerance if sentence_start else (part_end + next_offset) / 2):
                break
            current += 1
        offset, source_start, source_end = window[current]
        length = source_end - source_start
        if word["start"] > offset + length + SENTENCE_DRIFT:
            continue
        start = min(max(word["start"] - offset, 0.0), length - MIN_WORD)
        end = min(max(word["end"] - offset, start + MIN_WORD), length)
        placed.append({"text": word["text"], "start": round(source_start + start, 3), "end": round(source_start + end, 3)})
        sentence_start = word["text"][-1] in ".!?"
    for left, right in zip(placed, placed[1:]):
        # Two short words can be reported at the same moment; keep each visible.
        right["start"] = round(max(right["start"], left["start"] + MIN_WORD), 3)
        right["end"] = round(max(right["end"], right["start"] + MIN_WORD), 3)
        left["end"] = min(left["end"], right["start"])
    return placed


def transcribe(clip: Clip, ranges: list[Range], model: Path, language: str) -> dict:
    windows = plan_windows(ranges)
    chains, labels = [], []
    for w, window in enumerate(windows):
        for p, (_, start, end) in enumerate(window):
            label = f"[w{w}p{p}]"
            labels.append(label)
            # Pad every part up to where the next one starts; the last one fills the window.
            next_offset = window[p + 1][0] if p + 1 < len(window) else WINDOW
            length = round((next_offset - window[p][0]) * SAMPLE_RATE)
            chains.append(
                f"[a{len(labels) - 1}]atrim=start={start:.4f}:end={end:.4f},asetpts=PTS-STARTPTS,"
                f"apad=whole_len={length},atrim=end_sample={length}{label}"
            )
    sources = "".join(f"[a{i}]" for i in range(len(labels)))
    graph = (
        f"[0:a:0]aresample={SAMPLE_RATE},aformat=sample_fmts=flt:channel_layouts=mono,"
        f"asplit={len(labels)}{sources};" + ";".join(chains) + ";"
        f"{''.join(labels)}concat=n={len(labels)}:v=0:a=1,asetnsamples=n=1600,"
        # The model is opened by bare name from its own folder: Whisper cannot read paths with non-ASCII letters.
        f"whisper=model={escape_filter(model.name)}:language={escape_filter(language)}:queue={WINDOW:.0f}"
        f":max_len=1:format=json:destination=-[out]"
    )
    out = ffmpeg("-i", clip.path, "-filter_complex", graph, "-map", "[out]", "-f", "null", "-", cwd=model.parent).stdout
    heard: list[list[dict]] = [[] for _ in windows]
    detected = language
    for line in out.splitlines():
        if not line.startswith("{"):
            continue
        item = json.loads(line)
        detected = item.get("language") or detected
        start, end = item["start"] / 1000, item["end"] / 1000
        index = int(start // WINDOW)
        if item["text"].strip() and index < len(windows):
            heard[index].append(
                {"text": item["text"].strip(), "start": start - index * WINDOW, "end": end - index * WINDOW}
            )
    words = [word for window, items in zip(windows, heard) for word in place_words(window, items)]
    return {"source": str(clip.path), "language": detected, "words": words}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="+", help="video files or folders")
    parser.add_argument("--out", required=True, type=Path, help="project folder for the results")
    parser.add_argument("--lang", default="auto", help="pl, en, ... (default: detect)")
    parser.add_argument("--download-model", action="store_true", help=f"fetch the speech model if missing ({MODEL_SIZE})")
    args = parser.parse_args()
    check_ffmpeg("whisper")
    model = model_dir() / MODEL_NAME
    if not model.is_file():
        if not args.download_model:
            raise EditorError(
                f"The speech model is missing. Ask the user, then add --download-model to fetch {MODEL_NAME} "
                f"({MODEL_SIZE}, once) from huggingface.co into {model.parent}."
            )
        download_model(model)
    args.out.mkdir(parents=True, exist_ok=True)
    for path in find_clips(args.clips):
        clip = probe(path)
        ranges = speech_ranges(clip.path, clip.duration) if clip.has_audio else []
        if not ranges:
            print(f"{path.name}: no speech found, skipped")
            continue
        result = transcribe(clip, ranges, model, args.lang)
        target = args.out / f"{path.stem}.words.json"
        target.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"{path.name}: {len(result['words'])} words ({result['language']}) -> {target}")
        print("  " + " ".join(w["text"] for w in result["words"]))


if __name__ == "__main__":
    cli(main)
