"""将 4K60、立体声 AAC 的 MP4 封装为 Windows 单文件播放器。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from pack_player import pack

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--levels", type=int, choices=(8,16), default=16)
    args = parser.parse_args()
    if args.output.exists() or args.output.suffix.lower() != ".exe":
        parser.error("请选择尚不存在的 .exe 文件名")
    ff = os.getenv("FFMPEG") or shutil.which("ffmpeg")
    if not ff:
        from imageio_ffmpeg import get_ffmpeg_exe
        ff = get_ffmpeg_exe()
    env = os.environ.copy()
    env.pop("CPATH", None)
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        def run(*cmd):
            subprocess.run(cmd, check=True, cwd=root, env=env)
        base = [ff, "-nostdin", "-loglevel", "error", "-xerror", "-i", args.source.resolve()]
        run(*base, "-map", "0:a:0", "-c:a", "copy", "audio.m4a")
        run(*base, "-map", "0:V:0", "-vf", "fps=60,scale=320:180:flags=area",
            "-pix_fmt", "bgr24", "-f", "rawvideo", "frames.bgr")
        pack(root/"frames.bgr", root/"movie.asc", args.levels)
        (root/"assets.rc").write_text('101 RCDATA "movie.asc"\n102 RCDATA "audio.m4a"\n', encoding="ascii")
        run("windres", "assets.rc", "-O", "coff", "-o", "assets.o")
        run("g++", "-std=c++17", "-O3", "-Wall", "-Wextra", "-Werror", "-static", "-s",
            "-municode", "-mwindows", Path(__file__).resolve().with_name("player.cpp"),
            "assets.o", "-o", "player.exe", "-lmfplat", "-lmfreadwrite", "-lmfuuid",
            "-lshlwapi", "-lole32", "-lwinmm", "-lgdi32", "-lz")
        run(str(root/"player.exe"), "--verify")
        shutil.copyfile(root/"player.exe", args.output)

if __name__ == "__main__":
    main()
