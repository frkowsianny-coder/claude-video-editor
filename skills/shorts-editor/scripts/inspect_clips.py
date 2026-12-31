"""List clips and save a contact sheet of frames for each, so the footage can be looked at.

Usage: python inspect_clips.py CLIP_OR_FOLDER [...] --out FOLDER
"""
from __future__ import annotations

import argparse
from pathlib import Path

from media import check_ffmpeg, cli, contact_sheet, find_clips, probe


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("clips", nargs="+", help="video files or folders")
    parser.add_argument("--out", required=True, type=Path, help="project folder")
    args = parser.parse_args()
    check_ffmpeg()
    sheets = args.out / "frames"
    sheets.mkdir(parents=True, exist_ok=True)
    for number, path in enumerate(find_clips(args.clips), 1):
        clip = probe(path)
        shape = "vertical" if clip.height > clip.width else "horizontal"
        notes = [f"{clip.duration:.1f} s", f"{clip.width}x{clip.height} {shape}", f"{clip.fps:g} fps"]
        notes.append("sound" if clip.has_audio else "NO SOUND")
        if clip.is_hdr:
            notes.append("HDR (converted automatically)")
        sheet = contact_sheet(clip, sheets / f"{number:02}-{path.stem}.jpg")
        print(f"{clip.path}\n  {', '.join(notes)}\n  frames: {sheet.resolve()}")


if __name__ == "__main__":
    cli(main)
