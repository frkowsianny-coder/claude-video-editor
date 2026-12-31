"""Load and check edit.json, the file that describes a short."""
from __future__ import annotations

import json
from dataclasses import dataclass, field, fields
from pathlib import Path

from media import Clip, EditorError, audio_duration, probe

WIDTH, HEIGHT = 1080, 1920
FPS_CHOICES = (24, 25, 30, 50, 60)
TRANSITIONS = (
    "fade", "fadeblack", "fadewhite", "slideleft", "slideright", "slideup", "slidedown",
    "wipeleft", "wiperight", "circleopen", "zoomin", "hblur",
)


@dataclass
class Segment:
    src: str
    start: float
    end: float
    fit: str = "crop"  # crop: fill the frame, blur: whole picture over a blurred background
    focus: list[float] = field(default_factory=lambda: [0.5, 0.5])  # what to keep in frame, 0..1 across and down
    zoom: float = 1.0
    transition: str | None = None  # how this segment comes in; None is a hard cut
    transition_duration: float = 0.25
    clip: Clip | None = field(default=None, repr=False)


@dataclass
class Captions:
    words: list[str]
    max_words: int = 3
    size: int = 160
    position: float = 0.66
    color: str = "#FFFFFF"
    highlight: str = "#FFE600"
    font: str = "Arial Black"
    uppercase: bool = True


@dataclass
class Title:
    text: str
    start: float = 0.0
    end: float = 2.5
    position: float = 0.2
    size: int = 100


@dataclass
class Music:
    src: str
    volume: float = 0.25
    start: float = 0.0
    duck: bool = True


@dataclass
class Edit:
    folder: Path
    output: Path
    segments: list[Segment]
    fps: int = 30
    captions: Captions | None = None
    titles: list[Title] = field(default_factory=list)
    music: Music | None = None
    denoise: bool = False

    def frames(self, segment: Segment) -> int:
        return max(1, round((segment.end - segment.start) * self.fps))

    def transition_frames(self, index: int) -> int:
        segment = self.segments[index]
        return max(1, round(segment.transition_duration * self.fps)) if index and segment.transition else 0

    def starts(self) -> list[float]:
        """When each segment begins in the finished short, in seconds."""
        result, position = [], 0
        for i, segment in enumerate(self.segments):
            position -= self.transition_frames(i)
            result.append(position / self.fps)
            position += self.frames(segment)
        return result

    def duration(self) -> float:
        return self.starts()[-1] + self.frames(self.segments[-1]) / self.fps


def _build(kind, data, where: str, **internal):
    if not isinstance(data, dict):
        raise EditorError(f"{where}: expected an object with settings")
    allowed = {f.name for f in fields(kind)} - {"clip", "folder"}
    unknown = sorted(set(data) - allowed)
    if unknown:
        raise EditorError(f"{where}: unknown setting '{unknown[0]}'. Allowed: {', '.join(sorted(allowed))}")
    try:
        return kind(**data, **internal)
    except TypeError as error:
        raise EditorError(f"{where}: {str(error).replace('__init__() ', '')}") from error


def _number(value, where: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise EditorError(f"{where} must be a number from {low:g} to {high:g}, got {value!r}")
    return float(value)


def _check_segment(edit_folder: Path, segment: Segment, name: str, clips: dict[Path, Clip]) -> None:
    path = resolve(edit_folder, segment.src)
    if not path.is_file():
        raise EditorError(f"{name}: file not found: {path}")
    clip = clips.get(path) or clips.setdefault(path, probe(path))
    segment.clip = clip
    segment.start = _number(segment.start, f"{name}: start", 0, clip.duration)
    segment.end = _number(segment.end, f"{name}: end", 0, clip.duration + 0.1)
    if segment.end - segment.start < 0.1:
        raise EditorError(f"{name}: end ({segment.end}) must be at least 0.1 s after start ({segment.start})")
    if segment.fit not in ("crop", "blur"):
        raise EditorError(f"{name}: fit must be 'crop' or 'blur', got {segment.fit!r}")
    focus = segment.focus if isinstance(segment.focus, list) else [segment.focus, 0.5]
    if len(focus) != 2:
        raise EditorError(f"{name}: focus must be a number or [across, down]")
    segment.focus = [_number(v, f"{name}: focus", 0, 1) for v in focus]
    segment.zoom = _number(segment.zoom, f"{name}: zoom", 1, 4)
    segment.transition_duration = _number(segment.transition_duration, f"{name}: transition_duration", 0.05, 2)
    if segment.transition and segment.transition not in TRANSITIONS:
        raise EditorError(f"{name}: unknown transition {segment.transition!r}. Allowed: {', '.join(TRANSITIONS)}")


def resolve(folder: Path, value: str) -> Path:
    return (folder / Path(value).expanduser()).resolve()


def load_edit(path: str | Path) -> Edit:
    path = Path(path).expanduser().resolve()
    if not path.is_file():
        raise EditorError(f"File not found: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as error:
        raise EditorError(f"{path.name} is not valid JSON: {error}") from error
    if not isinstance(data, dict) or not data.get("segments"):
        raise EditorError(f"{path.name}: 'segments' must list at least one segment")
    folder = path.parent
    data = dict(data)
    data["segments"] = [_build(Segment, s, f"segment {i}") for i, s in enumerate(data["segments"], 1)]
    data["titles"] = [_build(Title, t, f"title {i}") for i, t in enumerate(data.get("titles") or [], 1)]
    for key, kind in (("captions", Captions), ("music", Music)):
        data[key] = _build(kind, data[key], key) if data.get(key) else None
    data["output"] = resolve(folder, data.get("output", "short.mp4"))
    edit = _build(Edit, data, path.name, folder=folder)

    if edit.fps not in FPS_CHOICES:
        raise EditorError(f"fps must be one of {FPS_CHOICES}, got {edit.fps!r}")
    clips: dict[Path, Clip] = {}
    for i, segment in enumerate(edit.segments, 1):
        _check_segment(folder, segment, f"segment {i}", clips)
    for i in range(1, len(edit.segments)):
        overlap = edit.transition_frames(i)
        shortest = min(edit.frames(edit.segments[i - 1]) - edit.transition_frames(i - 1), edit.frames(edit.segments[i]))
        if overlap and overlap >= shortest:
            raise EditorError(f"segment {i + 1}: the transition is longer than the segments it joins")
    if edit.output.suffix.lower() != ".mp4":
        raise EditorError(f"output must end with .mp4, got {edit.output.name}")
    if edit.output in clips:
        raise EditorError("output would overwrite one of the source clips. Choose another name.")
    if edit.captions:
        _number(edit.captions.max_words, "captions: max_words", 1, 8)
        _number(edit.captions.position, "captions: position", 0, 1)
        _number(edit.captions.size, "captions: size", 20, 400)
    for i, title in enumerate(edit.titles, 1):
        _number(title.position, f"title {i}: position", 0, 1)
        _number(title.size, f"title {i}: size", 20, 400)
        if not title.end > title.start >= 0:
            raise EditorError(f"title {i}: end must be after start")
    if edit.music:
        edit.music.volume = _number(edit.music.volume, "music: volume", 0, 2)
        length = audio_duration(resolve(folder, edit.music.src))
        edit.music.start = _number(edit.music.start, "music: start", 0, max(0.0, length - 0.5))
    return edit

