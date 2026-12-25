# Video to ASCII Art

逐帧把视频转成黑底白字的 H.264 MP4，输出保留完整画幅。默认每个字符占 12 × 12 像素，3840 × 2160 的视频每帧显示 320 列、180 行。减小 `--cell` 会保留更多图像细节，增大它会让字符更容易辨认。

## 运行

Windows 版本需要 Python 3.10 以上和 Consolas 粗体。安装依赖后，可将视频拖到 `convert.cmd` 上，结果保存在原视频旁，文件名以 `-ascii.mp4` 结尾。拖放默认启用 AMD AMF。若设备不支持 AMF，使用下面第一条转换命令走 CPU 编码。

```powershell
python -m pip install -r requirements.txt
python video.py input.mp4 output.mp4
python video.py input.mp4 output-amd.mp4 --amd --cell 12
```

程序优先使用环境变量 `FFMPEG` 指向的程序，然后查找 PATH 和 imageio-ffmpeg 自带的 FFmpeg。可用 `--font` 传入等宽字体路径。已存在的输出文件不会被覆盖。

发布包附带 Windows x64 的 `render.exe`。源码目录没有该文件时，启动器会用 GCC 临时编译同目录的 `render.c`。修改 C 源码后如有旧的可执行文件，需重新编译或用 `--renderer` 指向新版本。

## 渲染过程

1. FFmpeg 按面积采样为字符网格，将 BGR 数据送入 C 渲染器。
2. 每格的索引为 `(114*B + 587*G + 299*R) / 32000`，正整数除法向下取整，八档由暗到亮依次为 `" -~=oe#@"`，第一档为空格。
3. 渲染器将八张字模写入 NV12 亮度平面，色度保持中性。宽高不能整除格子尺寸时，各格最多相差一个像素。
4. FFmpeg 将画面编码为 H.264，复制输入音轨。音轨长于视频时保留尾音。源音频需兼容 MP4。转换期间使用临时文件，成功后再移动到目标位置。

适用于宽、高均为偶数的普通 SDR 视频，默认按输入报告的帧率输出恒定帧率。可变帧率片源会按采样时间重复或丢弃帧，可通过 `--fps 30000/1001` 指定精确帧率。仅取第一路非封面视频，不复制字幕。大分辨率高帧率视频需要足够的磁盘空间。

## 核对渲染结果

```powershell
python -B test_render.py
```

测试默认调用同目录下的渲染器，也可以将环境变量 `ASCII_RENDERER` 设为编译产物的完整路径。测试覆盖 256 个灰度值、三原色、连续帧、末行末列和不完整输入。
