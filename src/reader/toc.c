#include "toc.h"
#include "nav_draw.h"
#include "hal.h"

#define SCREEN_W 264
#define SCREEN_H 176
#define ROW_H    16
#define ROWS     10                 /* rows after the header bar */
#define HEAD_H   16

/* UTF-8 byte sequences we look for */
#define B_DI   0xE7, 0xAC, 0xAC     /* 第 */
#define B_ZH   0xE7, 0xAB, 0xA0     /* 章 */

static int is_byte(const uint8_t *p, const uint8_t *pat)
{
    return p[0] == pat[0] && p[1] == pat[1] && p[2] == pat[2];
}

int toc_build(toc_index *t, const uint8_t *text, uint32_t len)
{
    static const uint8_t di[3] = { B_DI };
    static const uint8_t zh[3] = { B_ZH };
    uint32_t i = 0;

    t->text = text;
    t->text_len = len;
    t->count = 0;

    while (i + 3 < len && t->count < TOC_MAX) {
        int at_line_start = (i == 0) || (text[i - 1] == '\n');
        if (at_line_start && is_byte(text + i, di)) {
            /* 第<digits or chinese numerals>章 within a short window */
            uint32_t j = i + 3;
            uint32_t lim = i + 40 < len ? i + 40 : len - 3;
            int numerals = 0;
            while (j < lim && numerals < 8) {
                if (text[j] >= '0' && text[j] <= '9') {
                    j++;
                    numerals++;
                } else if (text[j] >= 0xE4 && text[j] <= 0xE9 && !is_byte(text + j, zh)) {
                    /* a CJK numeral such as 一 二 十 百 千 零 两 (but not 章 itself) */
                    j += 3;
                    numerals++;
                } else {
                    break;
                }
            }
            if (numerals >= 1 && j + 3 <= len && is_byte(text + j, zh)) {
                uint32_t k = j + 3;
                while (k < len && text[k] != '\n')
                    k++;
                uint32_t hl = k - i;
                if (hl > 0xFFFF)
                    hl = 0xFFFF;
                t->off[t->count] = i;
                t->hlen[t->count] = (uint16_t)hl;
                t->count++;
                i = k;
                continue;
            }
        }
        i++;
    }
    return t->count;
}

int toc_find(const toc_index *t, uint32_t off)
{
    int lo = 0, hi = t->count - 1, best = 0;

    if (t->count == 0)
        return -1;
    while (lo <= hi) {
        int mid = (lo + hi) / 2;
        if (t->off[mid] <= off) {
            best = mid;
            lo = mid + 1;
        } else {
            hi = mid - 1;
        }
    }
    return best;
}

/* Copy at most max_chars characters of the heading into buf (UTF-8 safe). */
static int heading_text(const toc_index *t, int idx, char *buf, int cap, int max_chars)
{
    int p = 0;
    int chars = 0;
    const uint8_t *s = t->text + t->off[idx];
    int n = t->hlen[idx];

    while (p < cap - 4 && chars < max_chars && n > 0) {
        uint8_t c = *s;
        int need = (c < 0x80) ? 1 : (c < 0xE0 ? 2 : (c < 0xF0 ? 3 : 4));
        if (p + need >= cap - 4 || n < need)
            break;
        for (int k = 0; k < need; k++)
            buf[p++] = *s++;
        n -= need;
        chars++;
    }
    if (n > 0) {                                  /* truncated: append … */
        buf[p++] = (char)0xE2;
        buf[p++] = (char)0x80;
        buf[p++] = (char)0xA6;
    }
    buf[p] = 0;
    return p;
}

void toc_render(const toc_index *t, const te_font *f, int cursor, int top,
                uint8_t *fb, uint16_t stride)
{
    for (int i = 0; i < SCREEN_W / 8 * SCREEN_H; i++)
        fb[i] = 0;

    /* header: 目录  cursor/count */
    char hdr[48];
    int p = 0;
    const char *s0 = "\xe7\x9b\xae\xe5\xbd\x95";      /* 目录 */
    while (*s0) hdr[p++] = *s0++;
    hdr[p++] = ' ';
    hdr[p++] = ' ';
    p += nav_itoa((uint32_t)(cursor + 1), hdr + p);
    hdr[p++] = '/';
    p += nav_itoa((uint32_t)t->count, hdr + p);
    hdr[p] = 0;

    nav_fill(fb, stride, 0, 0, SCREEN_W, HEAD_H, 1);
    nav_draw_str(f, fb, stride, 4, 0, hdr, 0);

    if (t->count == 0) {
        nav_draw_str(f, fb, stride, 8, HEAD_H + 8, "\xe6\x97\xa0\xe7\x9b\xae\xe5\xbd\x95", 1);
        return;
    }

    char buf[80];
    for (int r = 0; r < ROWS; r++) {
        int idx = top + r;
        if (idx >= t->count)
            break;
        int y = HEAD_H + r * ROW_H;
        if (idx == cursor) {
            nav_fill(fb, stride, 0, y, SCREEN_W, ROW_H, 1);
            heading_text(t, idx, buf, sizeof(buf), 15);
            nav_draw_str(f, fb, stride, 4, y, buf, 0);
        } else {
            heading_text(t, idx, buf, sizeof(buf), 16);
            nav_draw_str(f, fb, stride, 4, y, buf, 1);
        }
    }
}

static void clamp_top(int *top, int cursor, int count)
{
    if (cursor < *top)
        *top = cursor;
    if (cursor >= *top + ROWS)
        *top = cursor - ROWS + 1;
    if (*top < 0)
        *top = 0;
    if (*top > count - ROWS && count > ROWS)
        *top = count - ROWS;
    if (*top < 0)
        *top = 0;
}

int toc_key(const toc_index *t, int *cursor, int *top, unsigned ev, unsigned held)
{
    int step = 0;

    if (ev & HK_BACK)
        return -1;
    if (ev & (HK_OK | HK_POWER))
        return 1;

    if (held & (HK_DOWN | HK_RIGHT))
        step = 1;
    else if (held & (HK_UP | HK_LEFT))
        step = -1;
    if (!step)
        return 0;

    if (held & (HK_RIGHT | HK_LEFT))
        step *= 10;                    /* left/right move a screen-ish step */

    *cursor += step;
    if (*cursor < 0)
        *cursor = 0;
    if (*cursor >= t->count)
        *cursor = t->count - 1;
    clamp_top(top, *cursor, t->count);
    return 0;
}