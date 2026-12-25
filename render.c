#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

// 输入先传指定数量的方形字模，之后每个字符格对应一个 BGR 三元组。
static unsigned level(const uint8_t *p, unsigned levels)
{
    return (114u * p[0] + 587u * p[1] + 299u * p[2]) * levels / 256000u;
}

int main(int argc, char **argv)
{
    if (argc != 4 && argc != 5) return 1;
    unsigned levels = argc == 5 ? (unsigned)atoi(argv[4]) : 8;
    if (levels != 8 && levels != 16) return 1;
    unsigned w = (unsigned)atoi(argv[1]), h = (unsigned)atoi(argv[2]);
    unsigned k = (unsigned)atoi(argv[3]);
    if (!w || !h || w > 16384 || h > 16384 || (w | h) % 2 || k < 6 || k > 64)
        return 1;
#ifdef _WIN32
    _setmode(_fileno(stdin), _O_BINARY);
    _setmode(_fileno(stdout), _O_BINARY);
#endif
    unsigned cols = (w+k-1)/k, rows = (h+k-1)/k;
    size_t bytes = (size_t)cols*rows*3, pixels = (size_t)w*h;
    uint8_t atlas[16*64*64];
    uint8_t *src = malloc(bytes), *dst = malloc(pixels*3/2);
    if (!src || !dst || fread(atlas, 1, levels*k*k, stdin) != levels*k*k) return 2;

    // NV12 的色度平面保持中性，每帧只更改亮度。
    memset(dst + pixels, 128, pixels/2);
    size_t n;
    while ((n = fread(src, 1, bytes, stdin)) == bytes)
    {
        for (unsigned y = 0; y < rows; ++y)
        {
            unsigned dy = y*h/rows, bh = (y+1)*h/rows - dy;
            for (unsigned x = 0; x < cols; ++x)
            {
                unsigned dx = x*w/cols, bw = (x+1)*w/cols - dx;
                const uint8_t *glyph = atlas + level(src + (y*cols+x)*3, levels)*k*k;
                uint8_t *out = dst + dy*w + dx;
                for (unsigned j = 0; j < bh; ++j)
                    memcpy(out+j*w, glyph+j*k, bw);
            }
        }
        if (fwrite(dst, 1, pixels*3/2, stdout) != pixels*3/2) return 3;
    }
    free(src);
    free(dst);
    return n || ferror(stdin) || fflush(stdout) ? 4 : 0;
}
