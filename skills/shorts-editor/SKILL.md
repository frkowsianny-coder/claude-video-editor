---
name: shorts-editor
description: Edits raw footage into a finished vertical short (9:16) for TikTok, YouTube Shorts and Instagram Reels, locally with FFmpeg. Cuts silence, adds punchy jump cuts, big word-by-word captions in Polish or English, a title, transitions, music that dips under speech, noise removal and correct loudness. Use it whenever the user wants to edit, cut, caption or assemble a short, reel or TikTok, turn a longer recording into shorts, or remove pauses from a talking video, even if they only say "do something with this clip". Polish requests count too, such as "zmontuj shorta", "zrób rolkę", "zrób z tego tiktoka", "wytnij ciszę", "dodaj napisy do filmu". Not for long horizontal videos, generating footage from text, or uploading to platforms.
---

# Shorts editor

You are the editor; the scripts are your tools. They handle the exact, repetitive work. You decide what is worth
keeping, where the picture should point and whether the result is any good.

Talk to the user in their language, in plain words. They care about the video, not about JSON or FFmpeg.

## What you need

- Python 3.10+ and FFmpeg 8+ (on Windows: `winget install Gyan.FFmpeg`). No Python packages.
- For captions: a speech model, 466 MB, downloaded once. Speech is recognised on this computer; nothing is uploaded.

Run the scripts from this skill's `scripts/` folder. Quote paths, because footage often has spaces in its names.
Use one project folder per short, for example `shorts/<topic>/` next to the footage. Everything you create goes there.
Source clips are never changed.

## Steps

### 1. Look at the footage

```
python scripts/inspect_clips.py CLIP_OR_FOLDER --out PROJECT
```

Open every contact sheet it lists. You need to know who or what is in the picture and where, or you will crop it out.

### 2. Get the words

```
python scripts/transcribe.py CLIP_OR_FOLDER --out PROJECT --lang pl
```

If the model is missing the script says so. Tell the user its size and that it comes from huggingface.co, and add
`--download-model` once they agree. Skip this step for footage without speech.

Read the transcript and fix misheard words in `PROJECT/<clip>.words.json`: names, brands, and words that make no sense
in context. Change only `text`, never the times. Mistakes in captions are the first thing viewers notice. Ask when you
cannot tell what was said.

### 3. Draft the cut

```
python scripts/autocut.py CLIP [CLIP...] --out PROJECT
```

This writes `PROJECT/edit.json` with the pauses removed and a zoom change on every cut. It is a starting point. Now edit
it as an editor would:

- **Open on the strongest moment.** People decide in about two seconds. Drop greetings and warm-up; if the best line comes
  late, move it to the front.
- **Cut what does not help**: repeated takes (keep the best one, usually the last), false starts, "yyy", side topics.
- **Aim the crop.** Set `focus` from what you saw in step 1. The default is the middle, which is often wrong for
  horizontal footage. Use `"fit": "blur"` when the whole width matters, such as a screen recording or a group.
- **Add a title** when the opening line alone does not say what the video is about.
- **Aim for 15 to 60 seconds** unless the user wants otherwise. YouTube counts up to 180 seconds as a Short.

For a long recording, read the transcript, suggest the few best moments with a one-line reason each, and make a separate
project for each one the user picks.

### 4. Show the plan

Before rendering, give the user a short summary: what stays, what goes, the order, the final length, the title and the
music. Wait for their answer, unless they already told you to just do it. Changing a plan is cheaper than changing a video.

### 5. Render and check

```
python scripts/render.py PROJECT/edit.json --preview
python scripts/check.py PROJECT/short.preview.mp4
```

Open the contact sheet that `check.py` saves and look at it critically: Is the subject in frame? Do captions cover a face?
Is the title readable? Fix `edit.json` and repeat until it is right. Then render without `--preview`, and check that file
as well.

### 6. Hand over

Give the user the path to the finished file and its length, and mention anything `check.py` warned about. Offer one or two
specific changes you would consider. You can see frames and measure sound, but you cannot watch or listen, so ask them to
play it once before publishing.

## edit.json

Paths can be absolute or relative to the file. Times are seconds in the source clip. Only `segments` is required.

```json
{
  "output": "short.mp4",
  "fps": 30,
  "denoise": false,
  "segments": [
    {"src": "C:/video/clip.mp4", "start": 12.4, "end": 15.1, "focus": [0.7, 0.4], "zoom": 1.0},
    {"src": "C:/video/clip.mp4", "start": 3.2, "end": 6.0, "focus": 0.7, "zoom": 1.15},
    {"src": "C:/video/screen.mp4", "start": 0, "end": 4, "fit": "blur", "transition": "slideleft"}
  ],
  "captions": {"words": ["clip.words.json"], "highlight": "#FFE600"},
  "titles": [{"text": "3 błędy\nw shortach", "start": 0, "end": 2.5}],
  "music": {"src": "music.mp3", "volume": 0.25}
}
```

**segments**, in the order they play:

| Setting | Meaning | Default |
|---|---|---|
| `src`, `start`, `end` | which part of which clip | required |
| `fit` | `crop` fills the screen, `blur` shows the whole picture over a blurred background | `crop` |
| `focus` | point to keep in frame: across, or `[across, down]`, from 0 (left, top) to 1 (right, bottom) | `[0.5, 0.5]` |
| `zoom` | 1 to 4; alternate about 1.0 and 1.15 to hide jump cuts | `1.0` |
| `transition` | how this segment comes in: `fade`, `fadeblack`, `fadewhite`, `slideleft`, `slideright`, `slideup`, `slidedown`, `wipeleft`, `wiperight`, `circleopen`, `zoomin`, `hblur` | hard cut |
| `transition_duration` | seconds | `0.25` |

Hard cuts keep the pace up. Save transitions for a change of topic or place.

**captions**: `words` (files from step 2), `max_words` (3), `size` (160), `position` (0.66, from the top), `color`
(`#FFFFFF`), `highlight` (`#FFE600`), `font` (`Arial Black`), `uppercase` (true). Captions follow the cuts by themselves.
Keep `position` between 0.2 and 0.72; lower down, the apps cover it with their own buttons and descriptions.

**titles**: `text`, `start` (0), `end` (2.5), `position` (0.2), `size` (100). Times are in the finished short.

**music**: `src`, `volume` (0.25), `start` (0), `duck` (true: quieter during speech). It loops and fades out at the end. Use
only music the user supplies, and remind them that platforms can mute or block tracks they have no rights to.

**denoise**: turn on for hiss, hum or a fan. Leave it off for clean recordings, because it dulls the voice slightly.

## When something is off

| Problem | What to do |
|---|---|
| Words are cut off at the start or end | `autocut.py --pad 0.15 --force`, or widen that segment by 0.1 s |
| Too many cuts, or pauses remain | raise or lower `--min-silence` (default 0.35) |
| Pauses are not found because of background noise | `--threshold -30`, then try nearby values; or cut using the word times |
| Wrong language or nonsense text | set `--lang` instead of letting it guess |
| Captions look plain or thin | the font is missing on this computer; set `font` to an installed heavy font |
| `ERROR: segment 4: ...` | the message names the segment to fix in `edit.json` |

`autocut.py --force` replaces `edit.json` along with your changes, so use it before you start editing.
