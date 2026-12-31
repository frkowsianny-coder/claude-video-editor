import subprocess
import unittest

from helpers import TempDirTest, make_clip

import media


class ProbeTest(TempDirTest):
    def test_reads_basic_facts(self):
        clip = media.probe(make_clip(self.tmp / "a.mp4", seconds=2))
        self.assertEqual((clip.width, clip.height, clip.fps), (640, 360, 30.0))
        self.assertAlmostEqual(clip.duration, 2.0, delta=0.1)
        self.assertTrue(clip.has_audio)
        self.assertFalse(clip.is_hdr)

    def test_no_audio(self):
        self.assertFalse(media.probe(make_clip(self.tmp / "a.mp4", audio=None)).has_audio)

    def test_rotated_phone_clip_reports_upright_size(self):
        source = make_clip(self.tmp / "a.mp4")
        rotated = self.tmp / "rotated.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", source, "-c", "copy", rotated], check=True
        )
        clip = media.probe(rotated)
        self.assertEqual((clip.width, clip.height), (360, 640))

    def test_missing_file_and_non_video(self):
        with self.assertRaisesRegex(media.EditorError, "File not found"):
            media.probe(self.tmp / "nope.mp4")
        text = self.tmp / "notes.mp4"
        text.write_text("not a video")
        with self.assertRaises(media.EditorError):
            media.probe(text)

    def test_find_clips_expands_folder_in_name_order(self):
        make_clip(self.tmp / "b.mp4", seconds=1)
        make_clip(self.tmp / "a.mp4", seconds=1)
        (self.tmp / "notes.txt").write_text("x")
        self.assertEqual([p.name for p in media.find_clips([str(self.tmp)])], ["a.mp4", "b.mp4"])

    def test_contact_sheet_survives_awkward_paths(self):
        folder = self.tmp / "Zażółć gęślą, Ola's [1]"
        folder.mkdir()
        clip = media.probe(make_clip(folder / "mój film.mp4"))
        sheet = media.contact_sheet(clip, folder / "podgląd.jpg")
        self.assertGreater(sheet.stat().st_size, 5000)


class FfmpegTest(unittest.TestCase):
    def test_missing_filter_is_named(self):
        media.check_ffmpeg("scale")
        with self.assertRaisesRegex(media.EditorError, "without: nosuchfilter"):
            media.check_ffmpeg("scale", "nosuchfilter")


class EscapeTest(unittest.TestCase):
    def test_escapes_both_levels(self):
        self.assertEqual(media.escape_filter("C:/a b"), "C\\\\:/a b")
        self.assertEqual(media.escape_filter("a,b"), "a\\,b")


if __name__ == "__main__":
    unittest.main()
