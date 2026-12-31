import unittest

from helpers import TempDirTest, make_clip

import autocut
import media
import speech
import transcribe


class SpeechRangesTest(TempDirTest):
    def test_finds_sound_between_silences(self):
        clip = media.probe(make_clip(self.tmp / "a.mp4", seconds=6, audio="gaps"))
        ranges = speech.speech_ranges(clip.path, clip.duration, pad=0.1)
        self.assertEqual(len(ranges), 3)
        for (start, end), expected in zip(ranges, (0, 2, 4)):
            self.assertAlmostEqual(start, max(0, expected - 0.1), delta=0.06)
            self.assertAlmostEqual(end, expected + 1.1, delta=0.06)

    def test_constant_sound_is_one_range(self):
        clip = media.probe(make_clip(self.tmp / "a.mp4", seconds=2))
        self.assertEqual(speech.speech_ranges(clip.path, clip.duration), [(0.0, clip.duration)])

    def test_noisy_room_still_splits(self):
        curve = [-38.0] * 50 + [-18.0] * 50 + [-38.0] * 50 + [-18.0] * 50
        level = speech.pick_threshold(curve)
        self.assertEqual(len(speech.ranges_above(curve, level, min_silence=0.35)), 2)

    def test_padding_never_overlaps(self):
        self.assertEqual(speech.pad_ranges([(1, 2), (2.1, 3)], 0.2, 3.05), [(0.8, 2.05), (2.05, 3.05)])


class WindowTest(unittest.TestCase):
    def test_long_speech_is_split_into_windows(self):
        windows = transcribe.plan_windows([(0, 60), (61, 63)])
        self.assertEqual([len(w) for w in windows], [1, 1, 2])
        for window in windows:
            offset, start, end = window[-1]
            self.assertLessEqual(offset + end - start, transcribe.WINDOW)

    def test_sentence_opening_in_the_pause_goes_to_the_next_part(self):
        window = [(0.0, 10.0, 12.0), (2.2, 20.0, 22.0)]
        words = [
            {"text": "Koniec.", "start": 1.0, "end": 2.05},
            {"text": "Po", "start": 2.02, "end": 2.15},
            {"text": "pierwsze", "start": 2.15, "end": 3.0},
        ]
        placed = transcribe.place_words(window, words)
        self.assertEqual([w["text"] for w in placed], ["Koniec.", "Po", "pierwsze"])
        self.assertAlmostEqual(placed[0]["end"], 12.0, delta=0.1)
        self.assertEqual(placed[1]["start"], 20.0)
        self.assertGreater(placed[2]["start"], placed[1]["start"])

    def test_text_invented_over_silence_is_dropped(self):
        placed = transcribe.place_words([(0.0, 5.0, 6.0)], [
            {"text": "Tak.", "start": 0.1, "end": 0.6}, {"text": "Napisy", "start": 9.0, "end": 9.5},
        ])
        self.assertEqual([w["text"] for w in placed], ["Tak."])


class AutocutTest(TempDirTest):
    def test_long_shots_split_between_words(self):
        words = [{"text": "x", "start": s, "end": s + 0.4} for s in (0, 1.2, 2.9, 4.1, 6.0)]
        parts = autocut.split_long([(0.0, 7.0)], words, max_shot=3.0)
        self.assertEqual(parts[0][0], 0.0)
        self.assertEqual(parts[-1][1], 7.0)
        self.assertAlmostEqual(parts[0][1], 2.9, delta=0.02)
        for left, right in zip(parts, parts[1:]):
            self.assertEqual(left[1], right[0])

    def test_draft_cuts_silence_and_alternates_zoom(self):
        clip = media.probe(make_clip(self.tmp / "a.mp4", seconds=6, audio="gaps"))
        plan = autocut.draft([clip], {}, 0.35, 0.08, 3.5, None)
        self.assertEqual([s["zoom"] for s in plan["segments"]], [1.0, 1.15, 1.0])
        self.assertLess(sum(s["end"] - s["start"] for s in plan["segments"]), 3.7)

    def test_clip_without_sound_is_kept_whole(self):
        clip = media.probe(make_clip(self.tmp / "a.mp4", seconds=2, audio=None))
        plan = autocut.draft([clip], {}, 0.35, 0.08, 3.5, None)
        self.assertEqual(len(plan["segments"]), 1)


if __name__ == "__main__":
    unittest.main()
