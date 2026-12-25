"""检查字模索引、边界和不完整的帧。用法见 README。"""
import os
from pathlib import Path
import subprocess
import unittest

from video import TABLE, LEGACY_TABLE, atlas

BIN = Path(os.environ.get("ASCII_RENDERER", Path(__file__).with_name(
    "render.exe" if os.name == "nt" else "render"))).resolve()


def run(width, height, data, k=12, levels=8):
    # 用不同亮度的纯色块标记每个字符，便于逐像素核对。
    tiles = b"".join(bytes([i]) * (k*k) for i in range(levels))
    return subprocess.run([BIN, str(width), str(height), str(k), str(levels)],
                          input=tiles+data, capture_output=True)


class RenderTests(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(LEGACY_TABLE, " -~=oe#@")
        bgr = b"".join(bytes([x]*3) for x in range(256))
        p = run(3072, 12, bgr)
        self.assertEqual(p.returncode, 0)
        line = b"".join(bytes([x//32])*12 for x in range(256))
        self.assertEqual(p.stdout, line*12 + bytes([128])*(3072*6))

    def test_sixteen_levels(self):
        self.assertEqual(len(set(TABLE)), 16)
        bgr = b"".join(bytes([x]*3) for x in range(256))
        p = run(3072, 12, bgr, levels=16)
        self.assertEqual(p.returncode, 0)
        line = b"".join(bytes([x//16])*12 for x in range(256))
        self.assertEqual(p.stdout, line*12 + bytes([128])*(3072*6))

    def test_calibration(self):
        font = "consolab.ttf" if os.name=="nt" else "DejaVuSansMono-Bold.ttf"
        self.assertEqual(atlas(12,font), atlas(12,font,8))
        for k in (6, 12, 24, 64):
            data = atlas(k,font,16)
            n = k*k
            self.assertEqual(len(data), 16*n)
            means = [sum(data[i:i+n])/n - 16 for i in range(0,len(data),n)]
            self.assertEqual(means[0], 0)
            for i in range(1,16):
                self.assertGreater(means[i], means[i-1])
                self.assertAlmostEqual(means[i], means[-1]*i/15, delta=1.0)

    def test_bad_levels(self):
        self.assertNotEqual(run(24,12,b"",levels=12).returncode, 0)

    def test_colors_and_order(self):
        data = bytes([255,0,0, 0,255,0, 0,0,255])
        p = run(36, 12, data*2)
        self.assertEqual(p.returncode, 0)
        line = bytes([0])*12 + bytes([4])*12 + bytes([2])*12
        self.assertEqual(p.stdout, (line*12 + bytes([128])*216)*2)

    def test_last_row_column(self):
        p = run(26, 14, bytes([255])*18)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout, bytes([7])*364 + bytes([128])*182)

    def test_short_frame(self):
        self.assertNotEqual(run(24,12,b"12345").returncode, 0)

    def test_invalid_dimensions(self):
        self.assertNotEqual(run(23,12,b"").returncode, 0)


if __name__ == "__main__":
    unittest.main()
