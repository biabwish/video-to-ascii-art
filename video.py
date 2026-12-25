"""使用 FFmpeg 和 C 字符渲染器转换完整视频。"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
from PIL import Image, ImageFont, ImageDraw

LEGACY_TABLE = " -~=oe#@"
TABLE = " .-:~=*?xeX#B&Q@"

def renderer(path, work):
    if path.is_file():
        return path.resolve()
    compiler = shutil.which("gcc") or shutil.which("cc")
    if not compiler:
        raise SystemExit("找不到渲染器。请安装 GCC 或用 --renderer 指向已编译的程序。")
    env = os.environ.copy()
    if os.name == "nt":
        # 避免外部 Linux 头文件覆盖 MinGW 自带的标准头文件。
        env.pop("CPATH", None)
    binary = Path(work) / ("render.exe" if os.name == "nt" else "render")
    sp.run([compiler, "-std=c17", "-O3", "-Wall", "-Wextra",
            Path(__file__).with_name("render.c"), "-o", binary], env=env, check=True)
    return binary.resolve()

def atlas(k, font, levels=8):
    # 保留八级默认值，兼容读取固定长度字模的旧播放器。
    face = ImageFont.truetype(font, 64)
    tiles = []
    for c in (TABLE if levels == 16 else LEGACY_TABLE):
        tile = Image.new("L", (44, 62), 0)
        ImageDraw.Draw(tile).text((22, 48), c, font=face, anchor="ms", fill=255)
        # 缩小后转换为视频有限范围的亮度。
        tiles.append(bytes((v * 219 + 127)//255 for v in
                           tile.resize((k,k), Image.Resampling.LANCZOS).tobytes()))
    if levels == 8:
        return bytes(v + 16 for tile in tiles for v in tile)
    if levels != 16:
        raise ValueError("仅支持 8 或 16 档")
    # 字体和字号会改变亮度。每次启动只校准一次，保持黑底和峰值。
    tiles.sort(key=sum)
    peak = sum(tiles[-1])
    data = bytearray()
    for i, tile in enumerate(tiles):
        target = round(peak*i/15)
        lo, hi = 0.0, 219.0
        for _ in range(19):
            gain = (lo + hi)/2
            scaled = bytes(min(219, round(gain*v)) for v in tile)
            if sum(scaled) < target:
                lo = gain
            else:
                hi = gain
        data.extend(16+v for v in scaled)
    return data

def probe(ff, path):
    info = sp.run([ff, "-hide_banner", "-i", path], stderr=sp.PIPE).stderr.decode(errors="replace")
    line = next((s for s in info.splitlines() if "Video:" in s and "attached pic" not in s), "")
    size = re.search(r"\b(\d{2,5})x(\d{2,5})\b", line)
    rate = re.search(r"([\d.]+) fps", line)
    if not size or not rate:
        raise ValueError("无法识别视频尺寸或帧率\n" + info)
    w,h = map(int, size.groups())
    if re.search(r"rotation of -?(?:90|270)\.", info):
        w,h = h,w
    fps = {"23.98":"24000/1001","29.97":"30000/1001","59.94":"60000/1001"}.get(rate[1],rate[1])
    return w,h,fps

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("input", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--cell", type=int, default=12)
    p.add_argument("--font", default="consolab.ttf" if os.name=="nt" else "DejaVuSansMono-Bold.ttf")
    p.add_argument("--amd", action="store_true")
    p.add_argument("--levels", type=int, choices=(8,16), default=16)
    p.add_argument("--fps")
    p.add_argument("--renderer", type=Path, default=Path(__file__).with_name("render.exe" if os.name=="nt" else "render"))
    a = p.parse_args()
    if a.output.exists() or a.output.suffix.lower() != ".mp4":
        p.error("请指定尚不存在的 .mp4 输出文件")
    ff = os.getenv("FFMPEG") or shutil.which("ffmpeg")
    if not ff:
        from imageio_ffmpeg import get_ffmpeg_exe
        ff = get_ffmpeg_exe()
    w,h,fps = probe(ff,a.input)
    fps = a.fps or fps
    k = a.cell
    if (w|h)%2 or max(w,h)>16384 or not 6<=k<=64:
        p.error("宽高需为偶数且不超过 16384，字符格大小为 6 到 64")
    cols,rows = (w+k-1)//k,(h+k-1)//k
    print(f"{w}x{h} @ {fps} fps, {cols}x{rows} cells", flush=True)
    tiles = atlas(k,a.font,a.levels)
    base = [ff,"-nostdin","-hide_banner","-loglevel","error","-xerror"]
    decode = base+["-i",a.input,"-map","0:V:0","-vf",f"fps={fps},scale={cols}:{rows}:flags=area",
                   "-pix_fmt","bgr24","-f","rawvideo","pipe:1"]
    codec = (["-c:v","h264_amf","-quality","speed","-rc","cqp","-qp_i","16","-qp_p","18"]
             if a.amd else ["-c:v","libx264","-preset","veryfast","-crf","16"])
    encode = base+["-stats","-f","rawvideo","-pixel_format","nv12","-video_size",f"{w}x{h}",
                   "-framerate",fps,"-i","pipe:0","-i",a.input,"-map","0:v","-map","1:a?",
                   *codec,"-c:a","copy","-movflags","+faststart"]
    procs = []
    with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
        target = Path(tmp)/"render.mp4"
        binary = renderer(a.renderer, tmp)
        try:
            d = sp.Popen(decode,stdout=sp.PIPE)
            procs.append(d)
            r = sp.Popen([binary,str(w),str(h),str(k),str(a.levels)],stdin=sp.PIPE,stdout=sp.PIPE)
            procs.append(r)
            e = sp.Popen(encode+[target],stdin=r.stdout)
            procs.append(e)
            r.stdout.close()
            with r.stdin, d.stdout:
                r.stdin.write(tiles)
                shutil.copyfileobj(d.stdout,r.stdin,1024*1024)
            for proc in procs:
                if proc.wait():
                    raise RuntimeError(f"转换失败，退出码 {proc.returncode}")
            target.rename(a.output)
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
                proc.wait()

if __name__ == "__main__":
    main()
