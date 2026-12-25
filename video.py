"""使用 FFmpeg 和 C 字符渲染器转换完整视频。"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess as sp
import tempfile
import sys
import threading
import time
from fractions import Fraction
from PIL import Image, ImageFont, ImageDraw

LEGACY_TABLE = " -~=oe#@"
TABLE = " .-:~=*?xeX#B&Q@"
VERSION = "1.1.0"

HARDWARE = ("nvidia", "amd", "intel")
ENCODERS = {
    "nvidia": ["-c:v", "h264_nvenc", "-preset", "p4", "-rc", "vbr", "-cq", "18", "-b:v", "0"],
    "amd": ["-c:v", "h264_amf", "-quality", "speed", "-rc", "cqp", "-qp_i", "16", "-qp_p", "18"],
    "intel": ["-c:v", "h264_qsv", "-preset", "medium", "-global_quality", "18", "-look_ahead", "0"],
    "cpu": ["-c:v", "libx264", "-preset", "veryfast", "-crf", "16"],
}


def probe_encoder(ff, device, w, h, fps):
    # 用正式转码的尺寸、帧率、NV12 格式和编码参数生成两帧，兼顾驱动和会话限制。
    cmd = [ff, "-nostdin", "-v", "error", "-xerror", "-f", "lavfi",
           "-i", f"color=s={w}x{h}:r={fps},format=nv12", "-frames:v", "2",
           *ENCODERS[device], "-f", "h264", "pipe:1"]
    try:
        result = sp.run(cmd, capture_output=True, timeout=12)
    except sp.TimeoutExpired:
        return "试编码超时"
    if result.returncode == 0 and result.stdout:
        return None
    errors = result.stderr.decode(errors="replace").strip().splitlines()
    return errors[0] if errors else "未生成 H.264 视频数据"


def select_encoder(ff, requested, w, h, fps):
    if requested == "cpu":
        return "cpu"
    for device in HARDWARE if requested == "auto" else (requested,):
        error = probe_encoder(ff, device, w, h, fps)
        if error is None:
            return device
        if requested != "auto":
            raise RuntimeError(f"{ENCODERS[device][1]} 不可用，{error}。请改用 --gpu auto 或 --gpu cpu")
    print("未检测到可用的硬件编码器，回退到 CPU。", file=sys.stderr)
    return "cpu"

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
    match = re.search(r"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", info)
    duration = (int(match[1])*3600 + int(match[2])*60 + float(match[3])) if match else None
    return w,h,fps,duration


def clock(seconds):
    minutes, sec = divmod(max(0, round(seconds)), 60)
    return f"{minutes//60:02}:{minutes%60:02}:{sec:02}"


class Progress:
    """按编码器实际输出帧数更新，文件封装成功后才显示完成。"""
    def __init__(self, duration, fps):
        self.duration = duration
        self.fps = fps
        self.start = time.monotonic()
        self.frames = 0

    def show(self, done=False):
        media = self.frames / self.fps
        speed = media / max(time.monotonic() - self.start, 0.001)
        if self.duration or done:
            ratio = 1 if done else min(0.999, media / self.duration)
            filled = int(ratio * 20)
            bar = "#" * filled + "-" * (20 - filled)
            prefix = f"[{bar}] {ratio:5.1%}"
        else:
            prefix = "[--.-%]"
        eta = clock((self.duration-media)/speed) if self.duration and speed else "--:--:--"
        if done:
            eta = "00:00:00"
        text = f"{prefix} {clock(media)}  {self.frames} frames  {speed:.2f}x  ETA {eta}"
        interactive = sys.stderr.isatty()
        print(text, file=sys.stderr, end="\r" if interactive and not done else "\n", flush=True)

    def read(self, pipe):
        # stdout 专门承载 FFmpeg 的键值对，诊断信息仍走 stderr。
        with pipe:
            for line in pipe:
                key, _, value = line.strip().partition(b"=")
                if key == b"frame" and value.strip().isdigit():
                    self.frames = int(value)
                elif key == b"progress":
                    self.show()

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=f"%(prog)s {VERSION}")
    p.add_argument("input", type=Path, help="输入视频路径")
    p.add_argument("output", type=Path, nargs="?", help="输出 MP4，默认在原文件旁生成 文件名-ascii.mp4")
    p.add_argument("-o","--output", dest="destination", type=Path, help="指定输出 MP4 路径")
    p.add_argument("--cell", type=int, default=12, help="字符格边长 6–64 像素，默认 12")
    p.add_argument("--font", default="consolab.ttf" if os.name=="nt" else "DejaVuSansMono-Bold.ttf", help="等宽字体路径")
    gpu = p.add_mutually_exclusive_group()
    gpu.add_argument("--gpu", choices=("auto", *HARDWARE, "cpu"), default="auto",
                     help="H.264 编码器，默认自动检测 NVIDIA、AMD、Intel，均不可用时使用 CPU")
    gpu.add_argument("--amd", action="store_const", const="amd", dest="gpu",
                     help="兼容旧版，等同于 --gpu amd")
    p.add_argument("--levels", type=int, choices=(8,16), default=16, help="灰度档数，默认 16")
    p.add_argument("--fps", help="指定输出帧率，如 30 或 30000/1001")
    p.add_argument("--renderer", type=Path, default=Path(__file__).with_name("render.exe" if os.name=="nt" else "render"), help=argparse.SUPPRESS)
    a = p.parse_args()
    if not a.input.is_file():
        p.error(f"找不到输入视频 {a.input}")
    if a.output and a.destination:
        p.error("只能指定一个输出路径")
    a.input = a.input.resolve()
    a.output = a.output or a.destination or a.input.with_name(a.input.stem+"-ascii.mp4")
    if a.output.exists() or a.output.suffix.lower() != ".mp4":
        p.error("请指定尚不存在的 .mp4 输出文件")
    bundled = Path(sys.executable).with_name("ffmpeg.exe")
    ff = os.getenv("FFMPEG") or (str(bundled) if getattr(sys,"frozen",False) and bundled.is_file() else shutil.which("ffmpeg"))
    if not ff:
        if getattr(sys, "frozen", False):
            p.error("找不到 ffmpeg.exe，请完整解压发布包")
        from imageio_ffmpeg import get_ffmpeg_exe
        ff = get_ffmpeg_exe()
    w,h,fps,duration = probe(ff,a.input)
    fps = a.fps or fps
    try:
        rate = Fraction(fps)
        if rate <= 0:
            raise ValueError
    except (ValueError,ZeroDivisionError):
        p.error("帧率必须是正数或正分数")
    fps = str(rate)
    k = a.cell
    if (w|h)%2 or max(w,h)>16384 or not 6<=k<=64:
        p.error("宽高需为偶数且不超过 16384，字符格大小为 6 到 64")
    cols,rows = (w+k-1)//k,(h+k-1)//k
    print(f"{w}x{h} @ {fps} fps, {cols}x{rows} cells", flush=True)
    tiles = atlas(k,a.font,a.levels)
    base = [ff,"-nostdin","-hide_banner","-loglevel","error","-xerror"]
    decode = base+["-i",a.input,"-map","0:V:0","-vf",f"fps={fps},scale={cols}:{rows}:flags=area",
                   "-pix_fmt","bgr24","-f","rawvideo","pipe:1"]
    if a.gpu != "cpu":
        print("正在试编码检测硬件支持…", file=sys.stderr, flush=True)
    device = select_encoder(ff, a.gpu, w, h, fps)
    print(f"编码器 {device} ({ENCODERS[device][1]})", flush=True)
    try:
        convert(a, base, decode, tiles, w, h, fps, duration, device)
    except EncoderStartError:
        if a.gpu != "auto" or device == "cpu":
            raise
        print("\n硬件编码启动失败，使用 CPU 重试 (libx264)。", file=sys.stderr, flush=True)
        convert(a, base, decode, tiles, w, h, fps, duration, "cpu")


class EncoderStartError(RuntimeError):
    pass


def convert(a, base, decode, tiles, w, h, fps, duration, device):
    codec = ENCODERS[device]
    k = a.cell
    encode = base+["-nostats","-stats_period","0.35","-progress","pipe:1",
                   "-f","rawvideo","-pixel_format","nv12","-video_size",f"{w}x{h}",
                   "-framerate",fps,"-i","pipe:0","-i",a.input,"-map","0:v","-map","1:a?",
                   *codec,"-c:a","copy","-movflags","+faststart"]
    procs = []
    monitor = None
    a.output.parent.mkdir(parents=True, exist_ok=True)
    progress = Progress(duration, float(Fraction(fps)))
    progress.show()
    with tempfile.TemporaryDirectory(dir=a.output.parent) as tmp:
        target = Path(tmp)/"render.mp4"
        binary = renderer(a.renderer, tmp)
        try:
            d = sp.Popen(decode,stdout=sp.PIPE)
            procs.append(d)
            r = sp.Popen([binary,str(w),str(h),str(k),str(a.levels)],stdin=sp.PIPE,stdout=sp.PIPE)
            procs.append(r)
            e = sp.Popen(encode+[target],stdin=r.stdout,stdout=sp.PIPE)
            procs.append(e)
            r.stdout.close()
            monitor = threading.Thread(target=progress.read, args=(e.stdout,))
            monitor.start()
            with r.stdin, d.stdout:
                r.stdin.write(tiles)
                shutil.copyfileobj(d.stdout,r.stdin,1024*1024)
            for proc in procs:
                if proc.wait():
                    raise RuntimeError(f"转换失败，退出码 {proc.returncode}")
            monitor.join()
            if not progress.frames:
                raise RuntimeError("视频没有可输出的帧")
            target.rename(a.output)
            progress.show(done=True)
            print(f"已保存 {a.output.resolve()}")
        except (BrokenPipeError, RuntimeError) as exc:
            # 仅对首帧前退出的编码进程重试，避免长视频中途失败后整片重做。
            if monitor and not progress.frames:
                # Windows 上管道关闭可能早于 FFmpeg 进程退出。
                try:
                    code = e.wait(timeout=4)
                except sp.TimeoutExpired:
                    code = None
                if code:
                    monitor.join()
                    if not progress.frames:
                        raise EncoderStartError(f"{codec[1]} 启动失败") from exc
            raise
        finally:
            for proc in procs:
                if proc.poll() is None:
                    proc.kill()
            for proc in procs:
                proc.wait()
            if monitor:
                monitor.join()

if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("已取消")
    except (OSError, ValueError, RuntimeError, sp.CalledProcessError) as exc:
        sys.exit(f"转换失败，{exc}")
