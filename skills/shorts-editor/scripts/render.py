"""Render a vertical short from edit.json.

Usage: python render.py FOLDER/edit.json [--preview]
--preview makes a small, quick version next to the final file name (short.preview.mp4).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from captions import build_ass
from edit_plan import HEIGHT, WIDTH, Edit, Segment, load_edit, resolve
from media import EditorError, check_ffmpeg, cli, ffmpeg

RATE = 48000
LOUDNESS = "I=-14:TP=-1.5:LRA=11"
HDR_TO_SDR = (
    "zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,tonemap=mobius:desat=0,"
    "zscale=t=bt709:m=bt709:r=tv,format=yuv420p,"
)
COLOR_TAGS = "setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709"
SQUARE_PIXELS = "scale=trunc(iw*sar/2)*2:ih,setsar=1,"


def crop_fractions(width: int, height: int, focus: list[float], zoom: float) -> tuple[float, float, float, float]:
    """The 9:16 window to keep, as shares of the picture: width, height, left, top."""
    aspect, target = width / height, WIDTH / HEIGHT
    w, h = (target / aspect, 1.0) if aspect > target else (1.0, aspect / target)
    w, h = w / zoom, h / zoom
    left = min(max(focus[0] - w / 2, 0.0), 1 - w)
    top = min(max(focus[1] - h / 2, 0.0), 1 - h)
    return w, h, left, top


def picture_filter(segment: Segment, width: int, height: int) -> str:
    clip = segment.clip
    head = SQUARE_PIXELS + (HDR_TO_SDR if clip.is_hdr else "")
    color = "out_color_matrix=bt709:out_range=tv"
    if segment.fit == "blur":
        inner = f"{round(width * segment.zoom / 2) * 2}"
        return (
            f"{head}split[back][front];"
            f"[back]scale={width // 4}:{height // 4}:force_original_aspect_ratio=increase,crop={width // 4}:{height // 4},"
            f"gblur=sigma=12,eq=brightness=-0.12,scale={width}:{height}:{color}[blurred];"
            f"[front]scale={inner}:{round(height * segment.zoom / 2) * 2}:force_original_aspect_ratio=decrease:"
            f"force_divisible_by=2:{color}[whole];"
            f"[blurred][whole]overlay=(W-w)/2:(H-h)/2,setsar=1"
        )
    w, h, left, top = crop_fractions(clip.width, clip.height, segment.focus, segment.zoom)
    return (
        f"{head}crop=iw*{w:.6f}:ih*{h:.6f}:iw*{left:.6f}:ih*{top:.6f},"
        f"scale={width}:{height}:flags=lanczos:{color},setsar=1"
    )


def continues(edit: Edit, index: int) -> bool:
    """True when segment index picks up exactly where the previous one stopped."""
    if index <= 0 or index >= len(edit.segments):
        return False
    before, after = edit.segments[index - 1], edit.segments[index]
    return before.clip.path == after.clip.path and abs(before.end - after.start) < 0.002


def render_segment(edit: Edit, index: int, target: Path, width: int, height: int) -> None:
    segment = edit.segments[index]
    frames = edit.frames(segment)
    length = frames / edit.fps
    samples = frames * RATE // edit.fps
    picture = (
        f"[0:v:0]fps={edit.fps}:start_time=0,{picture_filter(segment, width, height)},format=yuv420p,"
        f"tpad=stop=-1:stop_mode=clone,trim=end_frame={frames},setpts=PTS-STARTPTS[v]"
    )
    if segment.clip.has_audio:
        # Very short fades hide clicks at cuts, but would be audible inside continuous speech.
        fades = "" if continues(edit, index) else ",afade=t=in:d=0.008"
        fades += "" if continues(edit, index + 1) else f",afade=t=out:st={length - 0.008:.4f}:d=0.008"
        sound = (
            f"[0:a:0]aresample={RATE}:async=1:first_pts=0,aformat=sample_fmts=fltp:channel_layouts=stereo,"
            f"apad,atrim=end_sample={samples}{fades}[a]"
        )
    else:
        sound = f"anullsrc=r={RATE}:cl=stereo,atrim=end_sample={samples}[a]"
    ffmpeg(
        "-ss", f"{segment.start:.4f}", "-t", f"{length + 1:.4f}", "-i", segment.clip.path,
        "-filter_complex", f"{picture};{sound}", "-map", "[v]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "12", "-c:a", "pcm_s16le", target,
    )


def join_graph(edit: Edit, folder: Path) -> tuple[list[str], str, str]:
    """Inputs and filters that join the segments. Hard cuts are concatenated, transitions cross-faded."""
    runs: list[list[int]] = []
    for i in range(len(edit.segments)):
        if edit.transition_frames(i) or not runs:
            runs.append([])
        runs[-1].append(i)
    inputs, video, audio = [], [], []
    length = 0  # frames joined so far
    for r, run in enumerate(runs):
        listing = folder / f"run_{r}.txt"
        listing.write_text(
            "ffconcat version 1.0\n"
            + "".join(f"file seg_{i:04}.mov\nduration {edit.frames(edit.segments[i]) / edit.fps:.6f}\n" for i in run),
            encoding="utf-8",
        )
        inputs += ["-f", "concat", "-i", listing.name]
        run_length = sum(edit.frames(edit.segments[i]) for i in run)
        video.append(f"[{r}:v]settb=AVTB,fps={edit.fps}[v{r}]")
        audio.append(f"[{r}:a]aresample={RATE}[a{r}]")
        if r == 0:
            length = run_length
            continue
        overlap = edit.transition_frames(run[0])
        kind = edit.segments[run[0]].transition
        left_v, left_a = ("[v0]", "[a0]") if r == 1 else (f"[jv{r - 1}]", f"[ja{r - 1}]")
        seconds, offset = overlap / edit.fps, (length - overlap) / edit.fps
        video.append(f"{left_v}[v{r}]xfade=transition={kind}:duration={seconds:.6f}:offset={offset:.6f}[jv{r}]")
        audio.append(f"{left_a}[a{r}]acrossfade=d={seconds:.6f}[ja{r}]")
        length += run_length - overlap
    last = len(runs) - 1
    video.append(f"[{'jv' if last else 'v'}{last}]null[joined]")
    audio.append(f"[{'ja' if last else 'a'}{last}]anull[voice]")
    return inputs, ";".join(video), ";".join(audio)


def mix_sound(edit: Edit, folder: Path, inputs: list[str], graph: str) -> None:
    """Join speech, clean it, and lay music underneath that gets quieter while somebody speaks."""
    length = edit.duration()
    clean = "highpass=f=80,afftdn=nr=14:nf=-42:tn=1" if edit.denoise else "anull"
    if edit.music:
        music = edit.music
        fade = min(1.0, length / 4)
        inputs = inputs + ["-stream_loop", "-1", "-ss", f"{music.start:.3f}", "-i", str(resolve(edit.folder, music.src))]
        index = inputs.count("-i") - 1
        graph += (
            f";[voice]{clean},asplit[speech][key];"
            f"[{index}:a:0]aresample={RATE},aformat=channel_layouts=stereo,atrim=end={length:.4f},"
            f"volume={music.volume:.3f},afade=t=out:st={length - fade:.3f}:d={fade:.3f}[music];"
        )
        if music.duck:
            graph += "[music][key]sidechaincompress=threshold=0.02:ratio=8:attack=20:release=350[low];"
        else:
            graph += "[key]anullsink;[music]anull[low];"
        graph += "[speech][low]amix=inputs=2:normalize=0:duration=first[mix]"
    else:
        graph += f";[voice]{clean}[mix]"
    ffmpeg(*inputs, "-filter_complex", graph, "-map", "[mix]", "-t", f"{length:.6f}", "-c:a", "pcm_f32le", "mix.wav", cwd=folder)


def loudness_filter(folder: Path) -> str:
    """Second-pass loudness settings, based on measuring the mix. Silence is left alone."""
    log = ffmpeg(
        "-i", "mix.wav", "-af", f"loudnorm={LOUDNESS}:print_format=json", "-f", "null", "-", cwd=folder, loglevel="info"
    ).stderr
    measured = json.loads(re.findall(r"\{[^{}]*\}", log)[-1])
    if float(measured["input_i"]) < -60:
        return "anull"
    return (
        f"loudnorm={LOUDNESS}:linear=true:measured_I={measured['input_i']}:measured_TP={measured['input_tp']}"
        f":measured_LRA={measured['input_lra']}:measured_thresh={measured['input_thresh']}:offset={measured['target_offset']}"
    )


def render(edit: Edit, preview: bool = False) -> Path:
    width, height = (WIDTH // 2, HEIGHT // 2) if preview else (WIDTH, HEIGHT)
    target = edit.output.with_suffix(".preview.mp4") if preview else edit.output
    subtitles = build_ass(edit)  # before the slow part, so mistakes show up early
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="shorts-", ignore_cleanup_errors=True) as name:
        folder = Path(name)
        with ThreadPoolExecutor(max_workers=max(1, min(4, (os.cpu_count() or 2) // 2))) as pool:
            jobs = [
                pool.submit(render_segment, edit, i, folder / f"seg_{i:04}.mov", width, height)
                for i in range(len(edit.segments))
            ]
            for number, job in enumerate(jobs, 1):
                try:
                    job.result()
                except EditorError as error:
                    pool.shutdown(cancel_futures=True)
                    raise EditorError(f"segment {number}: {error}") from error
        inputs, video, audio = join_graph(edit, folder)
        mix_sound(edit, folder, inputs, audio)
        video += f";[joined]{COLOR_TAGS}"
        if subtitles:
            (folder / "text.ass").write_text(subtitles, encoding="utf-8")
            video += ",ass=text.ass"
        video += "[picture]"
        quality = ["-preset", "ultrafast", "-crf", "27"] if preview else ["-preset", "medium", "-crf", "19"]
        ffmpeg(
            *inputs, "-i", "mix.wav",
            "-filter_complex", f"{video};[{inputs.count('-i')}:a]{loudness_filter(folder)},aresample={RATE}[sound]",
            "-map", "[picture]", "-map", "[sound]", "-c:v", "libx264", *quality, "-profile:v", "high",
            "-pix_fmt", "yuv420p", "-r", edit.fps, "-c:a", "aac", "-b:a", "192k", "-ar", RATE, "-t", f"{edit.duration():.6f}",
            "-movflags", "+faststart", "result.mp4", cwd=folder,
        )
        partial = target.with_suffix(".part")
        partial.write_bytes((folder / "result.mp4").read_bytes())
        partial.replace(target)
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("edit", type=Path, help="path to edit.json")
    parser.add_argument("--preview", action="store_true", help="small and quick version")
    args = parser.parse_args()
    check_ffmpeg("ass", "zscale", "xfade", "loudnorm")
    edit = load_edit(args.edit)
    target = render(edit, args.preview)
    print(f"{len(edit.segments)} segments, {edit.duration():.1f} s: {target}")


if __name__ == "__main__":
    cli(main)
