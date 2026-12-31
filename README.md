# Shorts editor: skill do Claude

[English below](#english)

Mówisz Claude, co chcesz, a on montuje z Twoich nagrań gotowego pionowego shorta na TikToka, YouTube Shorts i Reels.

> „Zmontuj shorta z nagrania D:\filmy\wywiad.mp4. Wytnij ciszę, dodaj duże napisy i tytuł.”

**Co robi**

- wycina ciszę i robi szybkie cięcia ze zbliżeniami
- dodaje duże napisy słowo po słowie, po polsku i po angielsku
- kadruje poziome nagrania do pionu (9:16, 1080x1920)
- dodaje tytuł, przejścia i muzykę, która cichnie, gdy ktoś mówi
- usuwa szum i ustawia właściwą głośność
- pokazuje plan przed montażem i sprawdza gotowy film

Wszystko dzieje się na Twoim komputerze: nagrania nie są nigdzie wysyłane przez skrypty, a oryginały zostają nietknięte.
Claude ogląda tylko pojedyncze klatki i tekst wypowiedzi.

## Instalacja (Windows)

1. Zainstaluj FFmpeg 8 lub nowszy i Pythona 3.10 lub nowszego:

   ```powershell
   winget install Gyan.FFmpeg
   winget install Python.Python.3.12
   ```

2. Pobierz skill i skopiuj go do Claude:

   ```powershell
   git clone https://github.com/frkowsianny-coder/claude-video-editor
   New-Item -ItemType Directory -Force "$HOME\.claude\skills"
   Copy-Item -Recurse -Force claude-video-editor\skills\shorts-editor "$HOME\.claude\skills\"
   ```

3. Otwórz nową sesję Claude Code i napisz, co zmontować. Możesz też wpisać `/shorts-editor`.

Przy pierwszych napisach Claude zapyta o zgodę na pobranie modelu mowy (466 MB, jednorazowo, z huggingface.co).

Skill był sprawdzany na Windows 11. Na macOS i Linuksie potrzebny jest FFmpeg 8+ z filtrami `whisper`, `ass` i `zscale`.

## Dla ciekawych

Instrukcja dla Claude jest w [SKILL.md](skills/shorts-editor/SKILL.md), a skrypty w `skills/shorts-editor/scripts`. Testy:

```powershell
python -m unittest discover -s tests
```

---

## English

Tell Claude what you want and it edits your footage into a finished vertical short for TikTok, YouTube Shorts and Reels:
silence removed, jump cuts with zooms, big word-by-word captions (Polish and English), 9:16 framing, title, transitions,
music that dips under speech, noise removal and correct loudness. It shows you the plan first and checks the result.

The scripts run on your computer and upload nothing. Your source clips are never changed. Claude itself sees only still
frames and the transcript.

**Install:** you need FFmpeg 8+ and Python 3.10+. Clone this repository and copy `skills/shorts-editor` into
`~/.claude/skills/`, then start a new Claude Code session. The first time you ask for captions, Claude asks before
downloading a speech model (466 MB, once, from huggingface.co).

Tested on Windows 11. On macOS and Linux, FFmpeg must include the `whisper`, `ass` and `zscale` filters.

## Licencja / License

[MIT](LICENSE)
