#include "nav_draw.h"

static void blit_cp(const te_font *f, uint8_t *fb, uint16_t stride,
                    int x, int y, uint32_t cp, int black)
{
    int32_t gi = te_glyph_index(f, cp);
    if (gi < 0)
        gi = te_glyph_index(f, 0x25A1);
    if (gi < 0)
        return;

    uint16_t gw = f->width, gh = f->height;
    uint16_t bpr = (uint16_t)((gw + 7) / 8);
    const uint8_t *bm = f->bitmaps + (uint32_t)gi * bpr * gh;

    for (int py = 0; py < gh; py++) {
        int yy = y + py;
        if (yy < 0 || yy >= 176)
            continue;
        const uint8_t *row = bm + (uint32_t)py * bpr;
        for (int px = 0; px < gw; px++) {
            int xx = x + px;
            if (xx < 0 || xx >= 264)
                continue;
            int on = (row[px >> 3] & (0x80 >> (px & 7))) != 0;
            if (on != black)
                continue;
            if (black)
                fb[(uint32_t)yy * stride + (xx >> 3)] |= (uint8_t)(0x80 >> (xx & 7));
            else
                fb[(uint32_t)yy * stride + (xx >> 3)] &= (uint8_t)~(0x80 >> (xx & 7));
        }
    }
}

int nav_draw_str(const te_font *f, uint8_t *fb, uint16_t stride,
                 int x, int y, const char *s, int black)
{
    const uint8_t *p = (const uint8_t *)s;
    while (*p) {
        uint32_t used, cp = te_utf8_decode(p, 4, &used);
        blit_cp(f, fb, stride, x, y, cp, black);
        x += te_advance(f, cp);
        p += used;
    }
    return x;
}

int nav_str_width(const te_font *f, const char *s)
{
    const uint8_t *p = (const uint8_t *)s;
    int w = 0;
    while (*p) {
        uint32_t used, cp = te_utf8_decode(p, 4, &used);
        w += te_advance(f, cp);
        p += used;
    }
    return w;
}

void nav_fill(uint8_t *fb, uint16_t stride, int x, int y, int w, int h, int black)
{
    for (int j = 0; j < h; j++) {
        int yy = y + j;
        if (yy < 0 || yy >= 176)
            continue;
        for (int i = 0; i < w; i++) {
            int xx = x + i;
            if (xx < 0 || xx >= 264)
                continue;
            if (black)
                fb[(uint32_t)yy * stride + (xx >> 3)] |= (uint8_t)(0x80 >> (xx & 7));
            else
                fb[(uint32_t)yy * stride + (xx >> 3)] &= (uint8_t)~(0x80 >> (xx & 7));
        }
    }
}

int nav_itoa(uint32_t v, char *buf)
{
    char tmp[12];
    int n = 0;
    if (v == 0)
        tmp[n++] = '0';
    while (v) {
        tmp[n++] = (char)('0' + (v % 10));
        v /= 10;
    }
    for (int i = 0; i < n; i++)
        buf[i] = tmp[n - 1 - i];
    buf[n] = 0;
    return n;
}