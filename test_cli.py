"""测试已解压的 Windows CLI。设置 VIDEO_ASCII_EXE 后运行本文件。"""
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
import unittest


@unittest.skipUnless(os.getenv("VIDEO_ASCII_EXE"), "需指定解压后的 VIDEO_ASCII_EXE")
class CliTests(unittest.TestCase):
    def test_portable(self):
        exe = Path(os.environ["VIDEO_ASCII_EXE"]).resolve()
        ff = exe.with_name("ffmpeg.exe")
        env = os.environ.copy()
        env.pop("FFMPEG", None)
        env["PATH"] = os.path.join(os.environ["SystemRoot"], "System32")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp).resolve()
            source = folder/"中文 样片.mp4"
            target = folder/"中文 样片-ascii.mp4"
            sp.run([ff, "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=2", "-c:v", "libx264",
                    source], check=True)

            def cli(*args):
                return sp.run([exe,*args], env=env, cwd=folder, capture_output=True,
                              encoding="utf-8", timeout=90)

            result = cli(source)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(str(target), result.stdout)
            percentages = [float(v) for v in re.findall(r"([\d.]+)%", result.stderr)]
            self.assertEqual(percentages, sorted(percentages))
            self.assertEqual((percentages[0],percentages[-1]), (0,100))
            self.assertIn("60 frames", result.stderr)
            self.assertIn("ETA", result.stderr)
            self.assertTrue(target.is_file())
            saved = target.read_bytes()
            self.assertNotEqual(cli(source).returncode, 0)
            self.assertEqual(target.read_bytes(), saved)
            other = folder/"输出"/"八档.mp4"
            self.assertEqual(cli(source,"-o",other,"--levels","8").returncode, 0)
            sp.run([ff,"-v","error","-xerror","-i",other,"-f","null","-"], check=True)
            bad = cli(folder/"不存在.mp4")
            self.assertNotEqual(bad.returncode, 0)
            self.assertNotIn("100.0%", bad.stderr)


if __name__ == "__main__":
    unittest.main()
