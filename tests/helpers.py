"""Shared test set-up: import path and small synthetic clips made with FFmpeg."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "skills" / "shorts-editor" / "scripts"
sys.path.insert(0, str(SCRIPTS))


def make_clip(path, seconds=3, size="640x360", audio="tone", extra=(), video="testsrc2"):
    """audio: 'tone', 'gaps' (tone on for 1 s, off for 1 s) or None."""
    args = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"{video}{':' if '=' in video else '='}s={size}:r=30:d={seconds}"]
    if audio:
        volume = "volume='if(lt(mod(t,2),1),1,0)':eval=frame" if audio == "gaps" else "anull"
        args += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={seconds}", "-af", volume]
        args += ["-c:a", "aac"]
    args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", *extra, str(path)]
    subprocess.run(args, check=True)
    return Path(path)


class TempDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
