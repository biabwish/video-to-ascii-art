"""测试已解压的 Windows CLI。设置 VIDEO_ASCII_EXE 后运行本文件。"""
import os
from pathlib import Path
import re
import subprocess as sp
import tempfile
import unittest
from unittest.mock import patch

import video


class EncoderTests(unittest.TestCase):
    def test_startup_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp)/"in.mp4"
            src.touch()
            with (patch("sys.argv", ["video.py",str(src)]),
                  patch.dict(os.environ, {"FFMPEG":"ffmpeg"}),
                  patch("video.probe",return_value=(640,360,"30",1)),
                  patch("video.atlas",return_value=b""),
                  patch("video.select_encoder",return_value="nvidia"),
                  patch("video.convert",side_effect=[video.EncoderStartError(), None]) as convert):
                video.main()
                self.assertEqual([c.args[-1] for c in convert.call_args_list], ["nvidia", "cpu"])

    def choose(self, mode="auto"):
        return video.select_encoder("ffmpeg", mode, 3840, 2160, "60000/1001")

    @patch("video.probe_encoder")
    def test_auto_order(self, probe):
        for count, name in enumerate(("nvidia","amd","intel"), 1):
            probe.reset_mock()
            probe.side_effect = ["failed"]*(count-1) + [None]
            self.assertEqual(self.choose(), name)
            self.assertEqual([c.args[1] for c in probe.call_args_list],
                             ["nvidia","amd","intel"][:count])

    @patch("video.probe_encoder", return_value="failed")
    def test_fallback(self, probe):
        self.assertEqual(self.choose(), "cpu")
        self.assertEqual(probe.call_count, 3)
        probe.reset_mock()
        self.assertEqual(self.choose("cpu"), "cpu")
        probe.assert_not_called()
        with self.assertRaisesRegex(RuntimeError, "h264_qsv"):
            self.choose("intel")
        probe.assert_called_once()

    @patch("video.sp.run")
    def test_real_options_and_no_output(self, run):
        run.return_value = sp.CompletedProcess([], 0, b"h264 data", b"")
        for name, codec in (("nvidia","h264_nvenc"), ("intel","h264_qsv"), ("amd","h264_amf")):
            self.assertEqual(self.choose(name), name)
            args = run.call_args.args[0]
            self.assertIn("color=s=3840x2160:r=60000/1001,format=nv12", args)
            self.assertIn(codec, args)
        run.return_value = sp.CompletedProcess([], 0, b"", b"")
        with self.assertRaises(RuntimeError):
            self.choose("nvidia")
        run.side_effect = sp.TimeoutExpired("ffmpeg", 12)
        self.assertEqual(self.choose(), "cpu")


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
            self.assertRegex(result.stdout, r"h264_(nvenc|amf|qsv)|libx264")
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
            cpu = cli(source,"-o",other,"--levels","8","--gpu","cpu")
            self.assertEqual(cpu.returncode, 0, cpu.stderr)
            self.assertIn("libx264", cpu.stdout)
            sp.run([ff,"-v","error","-xerror","-i",other,"-f","null","-"], check=True)
            bad = cli(folder/"不存在.mp4")
            self.assertNotEqual(bad.returncode, 0)
            self.assertNotIn("100.0%", bad.stderr)


if __name__ == "__main__":
    unittest.main()
