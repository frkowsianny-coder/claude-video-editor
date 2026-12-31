"""Place words on the finished timeline and draw them as big word-by-word captions (ASS subtitles)."""
from __future__ import annotations

import json
import re
from pathlib import Path

from edit_plan import HEIGHT, WIDTH, Captions, Edit, Title, resolve
from media import EditorError

SIDE_MARGIN = 90  # keeps text clear of the buttons apps draw over the video
TEXT_WIDTH = WIDTH - 2 * SIDE_MARGIN
WIDE, NARROW = set("MWmw%@"), set("Iijlłrtf.,!'-:;|()")  # letter widths of a heavy font such as Arial Black
MAX_LINES = 2
SPACE = 0.24  # width of a space, as a share of the font size
PAUSE = 0.5  # a longer pause starts a new caption
LINGER = 0.25  # how long a caption may stay after its last word


def load_words(edit: Edit) -> dict[Path, list[dict]]:
    """Words for each source clip, keyed by the clip's path."""
    result: dict[Path, list[dict]] = {}
    for name in edit.captions.words if edit.captions else []:
        path = resolve(edit.folder, name)
        if not path.is_file():
            raise EditorError(f"captions: file not found: {path}")
        try:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            words = [{"text": str(w["text"]), "start": float(w["start"]), "end": float(w["end"])} for w in data["words"]]
            result[resolve(edit.folder, data["source"])] = words
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
            raise EditorError(f"captions: {path.name} is damaged ({error!r})") from error
    return result


def map_words(edit: Edit, words: dict[Path, list[dict]]) -> list[dict]:
    """Move words from clip time to short time. Words that were cut out disappear."""
    placed = []
    for segment, offset in zip(edit.segments, edit.starts()):
        for word in words.get(segment.clip.path, []):
            middle = (word["start"] + word["end"]) / 2
            if not word["text"].strip() or not segment.start <= middle < segment.end:
                continue
            placed.append({
                "text": word["text"].strip(),
                "start": max(word["start"], segment.start) - segment.start + offset,
                "end": min(word["end"], segment.end) - segment.start + offset,
            })
    return sorted(placed, key=lambda w: w["start"])


def line_count(texts: list[str], size: int) -> int:
    """How many lines the words take when wrapped to the width of the screen."""
    lines, used = 1, 0.0
    for text in texts:
        width = text_width(text) * size
        if used and used + SPACE * size + width > TEXT_WIDTH:
            lines, used = lines + 1, width
        else:
            used += (SPACE * size if used else 0) + width
    return lines


def group_words(words: list[dict], style: Captions) -> list[list[dict]]:
    """Split words into short captions at sentence ends, pauses and when two lines are full."""
    groups: list[list[dict]] = []
    for word in words:
        last = groups[-1] if groups else None
        if (
            last
            and len(last) < style.max_words
            and last[-1]["text"][-1] not in ".!?…"
            and word["start"] - last[-1]["end"] < PAUSE
            and line_count([shown(w["text"], style) for w in [*last, word]], style.size) <= MAX_LINES
        ):
            last.append(word)
        else:
            groups.append([word])
    return groups


def shown(text: str, style: Captions) -> str:
    return ass_text(text.upper() if style.uppercase else text)


def text_width(text: str) -> float:
    """Estimated width as a multiple of the font size, slightly on the safe side."""
    return sum(0.72 if c in WIDE else 0.34 if c in NARROW else 0.48 if c.islower() else 0.58 for c in text)


def fit_size(text: str, size: int) -> int:
    """Shrink the font when the longest word would not fit the width of the screen."""
    widest = max((text_width(part) for part in text.split()), default=0)
    return min(size, int(TEXT_WIDTH / widest)) if widest else size


def ass_color(value: str) -> str:
    match = re.fullmatch(r"#?([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})", str(value))
    if not match:
        raise EditorError(f"Color must look like #FFE600, got {value!r}")
    red, green, blue = match.groups()
    return f"&H{blue}{green}{red}&".upper()


def ass_time(seconds: float) -> str:
    total = max(0, round(seconds * 100))
    return f"{total // 360000}:{total // 6000 % 60:02}:{total // 100 % 60:02}.{total % 100:02}"


def ass_text(text: str) -> str:
    """Neutralise characters that ASS would read as commands."""
    return text.replace("\\", "/").replace("{", "(").replace("}", ")").replace("\r", "").replace("\n", "\\N")


def caption_events(groups: list[list[dict]], style: Captions) -> list[str]:
    events = []
    normal, active = ass_color(style.color), ass_color(style.highlight)
    y = round(HEIGHT * style.position)
    for g, group in enumerate(groups):
        texts = [shown(w["text"], style) for w in group]
        size = fit_size(" ".join(texts), style.size)
        limit = groups[g + 1][0]["start"] if g + 1 < len(groups) else float("inf")
        group_end = min(group[-1]["end"] + LINGER, limit)
        for i, word in enumerate(group):
            end = group[i + 1]["start"] if i + 1 < len(group) else group_end
            if end - word["start"] < 0.01:
                continue
            pop = r"\fscx82\fscy82\t(0,90,\fscx100\fscy100)" if i == 0 else ""
            line = " ".join(f"{{\\c{active}}}{t}{{\\c{normal}}}" if j == i else t for j, t in enumerate(texts))
            events.append(
                f"Dialogue: 0,{ass_time(word['start'])},{ass_time(end)},Caption,,0,0,0,,"
                f"{{\\an5\\pos({WIDTH // 2},{y})\\fs{size}{pop}}}{line}"
            )
    return events


def title_events(titles: list[Title]) -> list[str]:
    return [
        f"Dialogue: 1,{ass_time(t.start)},{ass_time(t.end)},Title,,0,0,0,,"
        f"{{\\an5\\pos({WIDTH // 2},{round(HEIGHT * t.position)})\\fs{fit_size(t.text, t.size)}}}{ass_text(t.text)}"
        for t in titles
    ]


def build_ass(edit: Edit) -> str | None:
    """The whole subtitle file, or None when there is nothing to write on screen."""
    style = edit.captions or Captions(words=[])
    events = title_events(edit.titles)
    if edit.captions:
        words = map_words(edit, load_words(edit))
        events += caption_events(group_words(words, style), style)
    if not events:
        return None
    font = style.font.replace(",", " ")
    columns = (
        "Name,Fontname,Fontsize,PrimaryColour,OutlineColour,BackColour,Bold,BorderStyle,Outline,Shadow,"
        "Alignment,MarginL,MarginR,MarginV,Encoding"
    )
    margins = f"5,{SIDE_MARGIN},{SIDE_MARGIN},0,1"
    return "\n".join([
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {WIDTH}", f"PlayResY: {HEIGHT}", "WrapStyle: 0",
        "ScaledBorderAndShadow: yes", "YCbCr Matrix: TV.709", "",
        "[V4+ Styles]", f"Format: {columns}",
        f"Style: Caption,{font},{style.size},&H00FFFFFF,&H00000000,&H80000000,0,1,9,4,{margins}",
        f"Style: Title,{font},100,&H00000000,&H00FFFFFF,&H00FFFFFF,0,3,18,0,{margins}", "",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text", *events, "",
    ])
