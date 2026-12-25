"""从 FFmpeg 输出的 320×180 BGR 帧构建可随机访问的 60 fps 字符流。"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import struct
import zlib
import numpy as np
from video import atlas

W, H, FPS = 320, 180, 60
BLOCK = W*H*3*FPS

def encode(raw, count=16):
    bgr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, H, W, 3)
    b,g,r = bgr.astype(np.uint32).transpose(3,0,1,2)
    levels = ((114*b+587*g+299*r)//(256000//count)).astype(np.uint8)
    # 每秒独立压缩，保留首帧，后续相同的字符变成连续的零。
    delta = levels.copy()
    np.bitwise_xor(levels[1:], levels[:-1], out=delta[1:])
    data = zlib.compress(delta, 6)
    recovered = np.frombuffer(zlib.decompress(data), np.uint8).reshape(levels.shape)
    if not np.array_equal(np.bitwise_xor.accumulate(recovered, axis=0), levels):
        raise ValueError("帧差分解码校验失败")
    return data, zlib.crc32(levels)

def pack(src, dst, levels=16):
    if levels not in (8,16):
        raise ValueError("仅支持 8 或 16 档")
    size = src.stat().st_size
    count, rem = divmod(size, W*H*3)
    if not count or rem:
        raise ValueError("输入帧不完整")
    blocks = (count+FPS-1)//FPS
    with src.open("rb") as f, dst.open("wb") as out, ThreadPoolExecutor(5) as pool:
        out.write(struct.pack("<4sI", b"ASC2" if levels == 16 else b"ASC1", count))
        out.write(atlas(12, "consolab.ttf", levels))
        table = out.tell()
        out.write(bytes(12*blocks))
        index = []
        pending = []
        for i in range(blocks):
            pending.append(pool.submit(encode, f.read(BLOCK), levels))
            if len(pending) == 6 or i+1 == blocks:
                for task in pending:
                    data, crc = task.result()
                    index.append((out.tell(), len(data), crc))
                    out.write(data)
                pending.clear()
        print(count, "frames,", out.tell(), "bytes")
        out.seek(table)
        for entry in index:
            out.write(struct.pack("<III", *entry))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("src", type=Path)
    parser.add_argument("dst", type=Path)
    parser.add_argument("--levels", type=int, choices=(8,16), default=16)
    args = parser.parse_args()
    pack(args.src, args.dst, args.levels)
