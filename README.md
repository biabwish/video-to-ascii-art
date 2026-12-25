# Video to ASCII Art

## Windows x64 命令行版

从 [GitHub Releases](https://github.com/biabwish/video-to-ascii-art/releases) 下载 Windows x64 ZIP 并完整解压。保留同目录下的 `video-ascii.exe` 和 `ffmpeg.exe`，无需另装 Python 或编译器。在解压目录打开 PowerShell，执行

```powershell
.\video-ascii.exe "D:\视频\片段.mp4"
.\video-ascii.exe "D:\视频\片段.mp4" -o "D:\输出\字符画.mp4" --levels 16 --cell 12
.\video-ascii.exe "input.mp4" "legacy.mp4" --levels 8 --gpu nvidia
.\video-ascii.exe --help
```

只提供输入路径时，结果保存在原视频旁，名称为 `片段-ascii.mp4`。程序自动创建输出目录，若同名文件已存在则停止。输入路径含空格时请使用双引号。

### 选择 H.264 编码器

默认使用 `--gpu auto`。程序按 NVIDIA、AMD、Intel 的顺序，使用输出尺寸和帧率试编码两帧 NV12 图像。通过后会显示选中的编码器。如果全部失败，或自动选中的硬件编码进程在报告首帧前启动失败，程序会尝试 CPU。转码中途失败不会自动重做整片。

| 参数 | 编码器 |
| --- | --- |
| `--gpu nvidia` | NVIDIA NVENC（h264_nvenc） |
| `--gpu amd` 或 `--amd` | AMD AMF（h264_amf） |
| `--gpu intel` | Intel Quick Sync Video（h264_qsv） |
| `--gpu cpu` | libx264，跳过硬件检测 |

手动指定硬件时需要对应的显卡和驱动。试编码失败会提示原因并退出，方便排查驱动问题。硬件加速仅用于视频编码，解码、缩放及字符渲染仍使用 CPU。

进度栏显示完成百分比、已编码的视频时长、帧数、处理速度和预计剩余时间（ETA）。速度 2x 表示每秒处理两秒画面。总时长取自容器，可能受尾音影响。时长未知时显示已处理帧数和速度，保存成功后才显示 100%。按 Ctrl+C 取消。进度写入标准错误，成功后在标准输出显示文件位置。

### 从源码打包 CLI

使用 Windows x64 Python、MinGW-w64 GCC 和 GPLv3 文本。打包目录需有足够空间容纳 Python 临时文件和 FFmpeg。

```powershell
python -m pip install -r requirements.txt pyinstaller
python build_cli.py dist --gpl "D:\licenses\GPL-3.0.txt"
```

## Windows 单文件播放器

双击封装好的 EXE 即可播放，无需原片、Python 或 FFmpeg。支持带媒体功能的 64 位 Windows 10/11。空格暂停或继续，左右方向键跳转 5 秒，Home 从头播放，F、F11 或双击切换全屏，Esc 退出全屏或关闭。无音频设备时静音播放。

重新封装需 Python 3.10+、requirements.txt 中的依赖、Consolas 粗体、带 zlib 的 MinGW-w64 g++ 和 windres。执行 `python build_player.py input.mp4 output.exe`。请使用与原片相同规格的 16:9 视频及同步起始的双声道 AAC 音轨，字符网格固定为 320 × 180，60 fps，原生画幅为 3840 × 2160。每分钟需约 622 MB 临时 BGR 空间。播放前会把完整音轨解码到内存，适用于短片。

播放器默认将 16 张 12 × 12 字模、字符流和音轨放入 Windows 资源（ASC2）。用 `--levels 8` 可生成原八档格式（ASC1）。每秒首帧独立保存，其余帧与上一帧按位异或，再按秒用 zlib 压缩。用解压后的字符 CRC 校验数据。无损范围为字符索引和原 AAC 数据，不保留原始彩色视频。可用 `--verify` 静默自检。

## MP4 输出

逐帧把视频转成黑底白字的 H.264 MP4，输出保留完整画幅。默认每个字符占 12 × 12 像素，3840 × 2160 的视频每帧显示 320 列、180 行。减小 `--cell` 会保留更多图像细节，增大它会让字符更容易辨认。

## 从源码运行

Windows 版本需要 Python 3.10 以上和 Consolas 粗体。安装依赖后，可将视频拖到 `convert.cmd` 上，自动选择编码器。结果保存在原视频旁，文件名以 `-ascii.mp4` 结尾。

```powershell
python -m pip install -r requirements.txt
python video.py input.mp4 output.mp4
python video.py input.mp4 output-intel.mp4 --gpu intel --cell 12
python video.py input.mp4 legacy.mp4 --levels 8
```

程序优先使用环境变量 `FFMPEG` 指向的程序，然后查找 PATH 和 imageio-ffmpeg 自带的 FFmpeg。可用 `--font` 传入等宽字体路径。已存在的输出文件不会被覆盖。

发布包附带 Windows x64 的 `render.exe`。源码目录没有该文件时，启动器会用 GCC 临时编译同目录的 `render.c`。修改 C 源码后如有旧的可执行文件，需重新编译或用 `--renderer` 指向新版本。

## 渲染过程

1. FFmpeg 按面积采样为字符网格，将 BGR 数据送入 C 渲染器。
2. 默认按 `(114*B + 587*G + 299*R) / 16000` 向下取整。Consolas 粗体 12 像素格的 16 个字符依次为 `" .-:~=*?xeX#B&Q@"`，首档是空格。启动时按字模实际平均亮度排序并调节笔画亮度，让各档尽量等距。换用其他字体或字号后顺序可能变化。八档模式保留原始字模及 `" -~=oe#@"` 的顺序，除数为 32000。
3. 渲染器将字符写入 NV12 亮度平面，色度保持中性。宽高不能整除格子尺寸时，各格最多相差一个像素。
4. FFmpeg 将画面编码为 H.264，复制输入音轨。音轨长于视频时保留尾音。源音频需兼容 MP4。转换期间使用临时文件，成功后再移动到目标位置。

适用于宽、高均为偶数的普通 SDR 视频，默认按输入报告的帧率输出恒定帧率。可变帧率片源会按采样时间重复或丢弃帧，可通过 `--fps 30000/1001` 指定精确帧率。仅取第一路非封面视频，不复制字幕。大分辨率高帧率视频需要足够的磁盘空间。

## 核对渲染结果

```powershell
python -B test_render.py
```

测试默认调用同目录下的渲染器，也可以将环境变量 `ASCII_RENDERER` 设为编译产物的完整路径。测试覆盖 256 个灰度值、三原色、连续帧、末行末列和不完整输入。
