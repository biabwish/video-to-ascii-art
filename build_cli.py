"""在 Windows x64 上构建包含 FFmpeg 的便携 CLI 包。"""
import argparse
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
from importlib.metadata import distribution

from video import VERSION
from imageio_ffmpeg import get_ffmpeg_exe


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path, help="发布包目录")
    p.add_argument("--gpl", type=Path, required=True, help="GPLv3 完整文本")
    args = p.parse_args()
    root = Path(__file__).resolve().parent
    name = f"video-ascii-v{VERSION}-windows-x64"
    dest = args.output.resolve()
    dest.mkdir(exist_ok=True, parents=True)
    env = os.environ.copy()
    env.pop("CPATH", None)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        release = base / name
        release.mkdir()
        renderer = base/"render.exe"
        sp.run(["gcc","-O3","-std=c17","-Wall","-Wextra","-Werror",
                root/"render.c","-o",renderer], env=env, check=True)
        sp.run([sys.executable,"-m","PyInstaller","--noconfirm","--onefile","--console",
                "--name","video-ascii","--distpath",release,"--log-level","WARN",
                "--exclude-module","imageio_ffmpeg","--exclude-module","numpy",
                "--exclude-module","tkinter","--add-binary",f"{renderer}{os.pathsep}.",
                root/"video.py"], cwd=base, env=env, check=True)
        shutil.copyfile(get_ffmpeg_exe(),release/"ffmpeg.exe")
        shutil.copyfile(root/"README.md",release/"README.md")
        licenses = release/"licenses"
        licenses.mkdir()
        shutil.copyfile(args.gpl,licenses/"GPL-3.0.txt")
        shutil.copyfile(Path(sys.base_prefix)/"LICENSE.txt",licenses/"Python.txt")
        for dep in ("pillow","pyinstaller"):
            dist = distribution(dep)
            for path in dist.files:
                if ".dist-info/licenses/" in str(path):
                    shutil.copyfile(dist.locate_file(path),licenses/(dep+"-"+path.name))
        info = sp.check_output([release/"ffmpeg.exe","-version"])
        (licenses/"FFmpeg.txt").write_bytes(
            b"FFmpeg (GPL v3 or later), distributed via imageio-ffmpeg.\n"
            b"https://www.gyan.dev/ffmpeg/builds/\nhttps://ffmpeg.org/download.html\n\n"+info)
        print(shutil.make_archive(str(dest/name),"zip",base, name))


if __name__ == "__main__":
    main()
