import json
import subprocess
import unittest

from helpers import TempDirTest, make_clip

import captions
import check
import media
import render
from edit_plan import Captions, load_edit


def pixel(path, at, x, y):
    out = subprocess.run(
        ["ffmpeg", "-v", "error", "-ss", str(at), "-i", str(path), "-frames:v", "1",
         "-vf", f"format=rgb24,crop=2:2:{x}:{y},scale=1:1", "-f", "rawvideo", "-"], capture_output=True, check=True,
    ).stdout
    return tuple(out[:3])


class EditTest(TempDirTest):
    def write(self, **data):
        path = self.tmp / "edit.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def write_words(self, source, *words):
        path = self.tmp / f"{source.stem}.words.json"
        items = [{"text": t, "start": s, "end": e} for t, s, e in words]
        path.write_text(json.dumps({"source": str(source), "language": "pl", "words": items}), encoding="utf-8")
        return path.name

    def render(self, preview=True, **data):
        return render.render(load_edit(self.write(**data)), preview=preview)


class PlanTest(EditTest):
    def assert_problem(self, text, **data):
        with self.assertRaisesRegex(media.EditorError, text):
            load_edit(self.write(**data))

    def test_mistakes_name_the_segment(self):
        make_clip(self.tmp / "a.mp4", seconds=2)
        good = {"src": "a.mp4", "start": 0, "end": 1}
        self.assert_problem("segment 2: file not found", segments=[good, {**good, "src": "b.mp4"}])
        self.assert_problem("segment 1: end must be a number", segments=[{**good, "end": 9}])
        self.assert_problem("segment 1: end .* after start", segments=[{**good, "start": 1, "end": 0.5}])
        self.assert_problem("segment 1: unknown setting 'zom'", segments=[{**good, "zom": 2}])
        self.assert_problem("segment 1: .*'end'", segments=[{"src": "a.mp4", "start": 0}])
        self.assert_problem("segment 2: unknown transition", segments=[good, {**good, "transition": "boom"}])
        self.assert_problem("longer than the segments", segments=[good, {**good, "transition": "fade", "transition_duration": 1.5}])
        self.assert_problem("at least one segment", segments=[])
        self.assert_problem("edit.json: unknown setting 'folder'", segments=[good], folder="x")

    def test_never_overwrites_a_source(self):
        make_clip(self.tmp / "a.mp4", seconds=2)
        self.assert_problem("overwrite", output="a.mp4", segments=[{"src": "a.mp4", "start": 0, "end": 1}])

    def test_timeline_accounts_for_transitions(self):
        make_clip(self.tmp / "a.mp4", seconds=3)
        part = {"src": "a.mp4", "start": 0, "end": 1}
        edit = load_edit(self.write(segments=[part, part, {**part, "transition": "fade", "transition_duration": 0.5}]))
        self.assertEqual(edit.starts(), [0, 1, 1.5])
        self.assertEqual(edit.duration(), 2.5)


class CaptionTest(EditTest):
    def test_words_follow_the_cuts(self):
        clip = make_clip(self.tmp / "a.mp4", seconds=4)
        name = self.write_words(clip, ("raz", 0.2, 0.5), ("wycięte", 1.2, 1.6), ("dwa", 3.1, 3.4))
        edit = load_edit(self.write(
            segments=[{"src": "a.mp4", "start": 3, "end": 4}, {"src": "a.mp4", "start": 0, "end": 1}],
            captions={"words": [name]},
        ))
        words = captions.map_words(edit, captions.load_words(edit))
        self.assertEqual([w["text"] for w in words], ["dwa", "raz"])
        self.assertAlmostEqual(words[0]["start"], 0.1)
        self.assertAlmostEqual(words[1]["start"], 1.2)

    def test_grouping(self):
        def groups(*words):
            return [[w["text"] for w in g] for g in captions.group_words(
                [{"text": t, "start": s, "end": s + 0.2} for t, s in words], Captions(words=[]))]
        self.assertEqual(groups(("a", 0), ("b", 0.2), ("c", 0.4), ("d", 0.6)), [["a", "b", "c"], ["d"]])
        self.assertEqual(groups(("Koniec.", 0), ("Nowe", 0.2)), [["Koniec."], ["Nowe"]])
        self.assertEqual(groups(("a", 0), ("b", 2)), [["a"], ["b"]])
        self.assertEqual(groups(("Wytnij", 0), ("wszystko,", 0.2), ("co", 0.4)), [["Wytnij", "wszystko,"], ["co"]])

    def test_commands_in_text_are_neutralised(self):
        self.assertEqual(captions.ass_text("{\\b1}a\nb"), "(/b1)a\\Nb")

    def test_longest_words_stay_inside_the_frame(self):
        clip = make_clip(self.tmp / "a.mp4", seconds=2, video="color=c=black", size="1080x1920")
        for word in ("najprawdopodobniej", "WWWWWWWWWW", "konstantynopolitańczykowianeczka"):
            name = self.write_words(clip, (word, 0, 2))
            out = self.render(segments=[{"src": "a.mp4", "start": 0, "end": 2}], captions={"words": [name]})
            log = media.ffmpeg("-ss", "1", "-i", out, "-frames:v", "1", "-vf", "bbox=min_val=60", "-f", "null", "-",
                               loglevel="info").stderr
            x1, x2 = (int(log.split(f"{k}:")[1].split()[0]) for k in ("x1", "x2"))
            self.assertGreaterEqual(x1, 35, word)  # preview is 540 px wide
            self.assertLessEqual(x2, 505, word)
            self.assertGreater(x2 - x1, 300, f"{word} should use most of the width")


class RenderTest(EditTest):
    def test_full_edit_passes_the_check(self):
        folder = self.tmp / "Zażółć, Ola's [1]"
        folder.mkdir()
        clip = make_clip(folder / "mój film.mp4", seconds=4)
        silent = make_clip(folder / "bez dźwięku.mp4", seconds=2, audio=None, size="360x640")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=220:d=1", folder / "muzyka.wav"], check=True)
        before = clip.read_bytes()
        name = self.write_words(clip, ("Cześć", 0.2, 0.6), ("wszystkim!", 0.6, 1.1))
        out = self.render(
            preview=False, output="gotowe/mój short.mp4", denoise=True,
            segments=[
                {"src": str(clip), "start": 0, "end": 1.5, "focus": 0.7},
                {"src": str(clip), "start": 2, "end": 3, "zoom": 1.2},
                {"src": str(silent), "start": 0, "end": 1.5, "transition": "slideleft"},
                {"src": str(clip), "start": 3, "end": 4, "fit": "blur", "transition": "fade"},
            ],
            captions={"words": [name]}, titles=[{"text": "Tytuł\nw dwóch liniach"}],
            music={"src": str(folder / "muzyka.wav"), "volume": 0.3},
        )
        result = media.probe(out)
        facts, warnings, errors = check.examine(result)
        self.assertEqual(errors, [])
        self.assertEqual((result.width, result.height, result.fps), (1080, 1920, 30))
        self.assertAlmostEqual(result.duration, 5 - 2 * 8 / 30, delta=0.05)
        self.assertEqual(clip.read_bytes(), before)
        tags = media.run(["ffprobe", "-v", "error", "-select_streams", "v", "-show_entries",
                          "stream=color_space,color_transfer,color_primaries", "-of", "csv=p=0", out]).stdout.strip()
        self.assertEqual(tags, "bt709,bt709,bt709")

    def test_silent_footage_alone(self):
        make_clip(self.tmp / "a.mp4", seconds=2, audio=None)
        out = self.render(segments=[{"src": "a.mp4", "start": 0, "end": 2}])
        _, warnings, errors = check.examine(media.probe(out))
        self.assertIn("the short is silent", warnings)
        self.assertEqual([e for e in errors if "9:16" not in e], [])

    def test_many_cuts_keep_exact_length(self):
        make_clip(self.tmp / "a.mp4", seconds=6)
        out = self.render(segments=[{"src": "a.mp4", "start": i * 0.13, "end": i * 0.13 + 0.37} for i in range(40)])
        lengths = check.stream_lengths(out)
        self.assertAlmostEqual(lengths["video"], 40 * 11 / 30, delta=0.001)
        self.assertAlmostEqual(lengths["audio"], lengths["video"], delta=0.03)

    def test_focus_picks_the_side(self):
        clip = self.tmp / "a.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=320x360:d=1:r=30", "-f", "lavfi",
                        "-i", "color=blue:s=320x360:d=1:r=30", "-filter_complex", "hstack", "-pix_fmt", "yuv420p", clip], check=True)
        for focus, channel in ((0.1, 0), (0.9, 2)):
            out = self.render(segments=[{"src": "a.mp4", "start": 0, "end": 1, "focus": focus}])
            self.assertGreater(pixel(out, 0.5, 270, 480)[channel], 180)

    def test_rotated_phone_clip_is_upright(self):
        source = self.tmp / "s.mp4"
        # Top half red once the phone's rotation flag is applied.
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=red:s=360x320:d=1:r=30", "-f", "lavfi", "-i",
                        "color=blue:s=360x320:d=1:r=30", "-filter_complex", "vstack,transpose=1", "-pix_fmt", "yuv420p", source], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", source, "-c", "copy", self.tmp / "a.mp4"], check=True)
        out = self.render(segments=[{"src": "a.mp4", "start": 0, "end": 1}])
        self.assertGreater(pixel(out, 0.5, 270, 100)[0], 180)
        self.assertGreater(pixel(out, 0.5, 270, 860)[2], 180)

    def test_hdr_phone_clip_becomes_sdr(self):
        make_clip(self.tmp / "a.mp4", seconds=1, video="color=c=gray", extra=(
            "-vf", "setparams=colorspace=bt2020nc:color_primaries=bt2020:color_trc=arib-std-b67:range=tv"))
        self.assertTrue(media.probe(self.tmp / "a.mp4").is_hdr)
        for fit in ("crop", "blur"):
            out = self.render(segments=[{"src": "a.mp4", "start": 0, "end": 1, "fit": fit}])
            self.assertFalse(media.probe(out).is_hdr)
            self.assertTrue(60 < pixel(out, 0.5, 270, 480)[1] < 245)


if __name__ == "__main__":
    unittest.main()
