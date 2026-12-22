#include "nav.h"
#include "nav_draw.h"
#include "hal.h"
#include "flash_wr.h"

#define SCREEN_W 264
#define SCREEN_H 176
#define ROW_H    16
#define LIST_ROWS 10        /* row0 jump, rows1..8 bookmarks, row9 save */

void nav_init(nav_state *n, const te_font *f, uint32_t page_count, uint32_t cur_page)
{
    n->font = f;
    n->page_count = page_count ? page_count : 1;
    n->cur_page = cur_page;
    for (int i = 0; i < NAV_MAX_BM; i++)
        n->bm[i] = NAV_BM_EMPTY;
    n->mode = 0;
    n->cursor = 0;
    n->entry_page = cur_page;
    n->target_page = 0;
}

static void row_text(const nav_state *n, int row, char *buf, int cap)
{
    /* builds a UTF-8 label; keeps it short enough for the 264px row */
    int p = 0;
    if (row == 0) {
        const char *s = "\xe8\xb7\xb3\xe8\xbd\xac\xe5\x88\xb0\xe9\xa1\xb5\xe2\x80\xa6"; /* 跳转到页… */
        while (*s && p < cap - 1) buf[p++] = *s++;
    } else if (row >= 1 && row <= NAV_MAX_BM) {
        int slot = row - 1;
        const char *s = "\xe4\xb9\xa6\xe7\xad\xbe"; /* 书签 */
        while (*s && p < cap - 1) buf[p++] = *s++;
        p += nav_itoa((uint32_t)(slot + 1), buf + p);
        buf[p++] = ' '; buf[p++] = ' ';
        if (n->bm[slot] == NAV_BM_EMPTY) {
            const char *e = "\xe7\xa9\xba"; /* 空 */
            while (*e && p < cap - 1) buf[p++] = *e++;
        } else {
            const char *d = "\xe7\xac\xac"; /* 第 */
            while (*d && p < cap - 1) buf[p++] = *d++;
            p += nav_itoa(n->bm[slot] + 1, buf + p);
            const char *y = "\xe9\xa1\xb5"; /* 页 */
            while (*y && p < cap - 1) buf[p++] = *y++;
        }
    } else {
        const char *s = "\xe4\xbf\x9d\xe5\xad\x98\xe5\xbd\x93\xe5\x89\x8d\xe9\xa1\xb5"; /* 保存当前页 */
        while (*s && p < cap - 1) buf[p++] = *s++;
    }
    buf[p] = 0;
}

void nav_render(const nav_state *n, uint8_t *fb, uint16_t stride)
{
    for (int i = 0; i < SCREEN_W / 8 * SCREEN_H; i++)
        fb[i] = 0;

    char buf[64];
    if (n->mode == 0) {
        /* title */
        int p = 0;
        const char *t = "\xe5\xaf\xbc\xe8\x88\xaa  \xe7\xac\xac"; /* 导航  第 */
        while (*t) buf[p++] = *t++;
        p += nav_itoa(n->cur_page + 1, buf + p);
        buf[p++] = '/';
        p += nav_itoa(n->page_count, buf + p);
        const char *y = "\xe9\xa1\xb5"; /* 页 */
        while (*y) buf[p++] = *y++;
        buf[p] = 0;
        nav_draw_str(n->font, fb, stride, 4, 0, buf, 1);

        for (int r = 0; r < LIST_ROWS; r++) {
            int y = ROW_H + r * ROW_H;
            int sel = (r == n->cursor);
            if (sel)
                nav_fill(fb, stride, 0, y, SCREEN_W, ROW_H, 1);
            row_text(n, r, buf, sizeof(buf));
            nav_draw_str(n->font, fb, stride, 6, y, buf, sel ? 0 : 1);
        }
    } else {
        const char *t = "\xe8\xb7\xb3\xe8\xbd\xac\xe5\x88\xb0\xe9\xa1\xb5"; /* 跳转到页 */
        nav_draw_str(n->font, fb, stride, 4, 8, t, 1);
        char num[16];
        nav_itoa(n->entry_page + 1, num);
        nav_draw_str(n->font, fb, stride, 4, 40, num, 1);
        const char *h1 = "\xe4\xb8\x8a\xe4\xb8\x8b\xc2\xb1" "1 \xe5\xb7\xa6\xe5\x8f\xb3\xc2\xb1" "10"; /* 上下±1 左右±10 */
        nav_draw_str(n->font, fb, stride, 4, 80, h1, 1);
        const char *h2 = "\xe5\xa4\xa7\xe5\x9c\x86\xe7\xa1\xae\xe8\xae\xa4 \xe5\xb0\x8f\xe5\x9c\x86\xe8\xbf\x94\xe5\x9b\x9e"; /* 大圆确认 小圆返回 */
        nav_draw_str(n->font, fb, stride, 4, 104, h2, 1);
    }
}

int nav_key(nav_state *n, unsigned ev, unsigned held)
{
    (void)held;
    if (n->mode == 0) {
        if (ev & HK_UP) {
            n->cursor = (n->cursor + LIST_ROWS - 1) % LIST_ROWS;
        } else if (ev & HK_DOWN) {
            n->cursor = (n->cursor + 1) % LIST_ROWS;
        } else if (ev & HK_BACK) {
            return NAV_ACT_EXIT;
        } else if (ev & HK_OK) {
            if (n->cursor == 0) {
                n->mode = 1;
                n->entry_page = n->cur_page;
            } else if (n->cursor >= 1 && n->cursor <= NAV_MAX_BM) {
                uint32_t b = n->bm[n->cursor - 1];
                if (b != NAV_BM_EMPTY && b < n->page_count) {
                    n->target_page = b;
                    return NAV_ACT_JUMP;
                }
            } else {
                return NAV_ACT_SAVE;
            }
        }
        return NAV_ACT_NONE;
    }

    /* mode 1: page-number entry */
    if (ev & HK_BACK) {
        n->mode = 0;
        return NAV_ACT_NONE;
    }
    if (ev & HK_OK) {
        n->target_page = n->entry_page;
        return NAV_ACT_JUMP;
    }
    int32_t v = (int32_t)n->entry_page;
    if (ev & HK_UP) v += 1;
    if (ev & HK_DOWN) v -= 1;
    if (ev & HK_RIGHT) v += 10;
    if (ev & HK_LEFT) v -= 10;
    if (v < 0) v = 0;
    if (v >= (int32_t)n->page_count) v = (int32_t)n->page_count - 1;
    n->entry_page = (uint32_t)v;
    return NAV_ACT_NONE;
}

#define NAV_BM_MAGIC 0x3156414Eu   /* "NAV1" */

int nav_bm_load(nav_state *n, uint32_t flash_addr)
{
    uint8_t buf[40];
    if (flash_read(flash_addr, buf, 40))
        return -1;
    uint32_t magic = (uint32_t)buf[0] | ((uint32_t)buf[1] << 8) |
                     ((uint32_t)buf[2] << 16) | ((uint32_t)buf[3] << 24);
    if (magic != NAV_BM_MAGIC)
        return -1;
    for (int i = 0; i < NAV_MAX_BM; i++) {
        const uint8_t *p = buf + 8 + i * 4;
        n->bm[i] = (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
                   ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
        if (n->bm[i] >= n->page_count)
            n->bm[i] = NAV_BM_EMPTY;
    }
    return 0;
}

int nav_bm_save(const nav_state *n, uint32_t flash_addr)
{
    uint8_t buf[40];
    buf[0] = (uint8_t)NAV_BM_MAGIC;
    buf[1] = (uint8_t)(NAV_BM_MAGIC >> 8);
    buf[2] = (uint8_t)(NAV_BM_MAGIC >> 16);
    buf[3] = (uint8_t)(NAV_BM_MAGIC >> 24);
    buf[4] = NAV_MAX_BM; buf[5] = 0; buf[6] = 0; buf[7] = 0;
    for (int i = 0; i < NAV_MAX_BM; i++) {
        uint32_t v = n->bm[i];
        buf[8 + i * 4] = (uint8_t)v;
        buf[9 + i * 4] = (uint8_t)(v >> 8);
        buf[10 + i * 4] = (uint8_t)(v >> 16);
        buf[11 + i * 4] = (uint8_t)(v >> 24);
    }
    if (flash_erase_4k(flash_addr))
        return -1;
    return flash_prog(flash_addr, buf, 40) ? -1 : 0;
}