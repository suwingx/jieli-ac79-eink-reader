/*
 * Text layout core. See text_engine.h for the contract.
 *
 * There is exactly one place that decides where a line ends: te_next_line().
 * Pagination and rendering both consume it, so the page table and the pixels
 * cannot drift apart - a bug that cost a debugging session when the two walks
 * were written separately.
 *
 * Every position is a byte offset into the original UTF-8 text.
 */
#include "text_engine.h"

#define MAX_LINE 128

#ifdef TE_DEBUG_LINES
#define TE_EMIT(tag) do { \
        extern int printf(const char *, ...); \
        int tsum_ = 0; \
        printf("%s off=%u n=%d x0=%d advs:", tag, out->first_off, out->n, out->x0); \
        for (int q_ = 0; q_ < out->n; q_++) { \
            printf(" %d", out->cells[q_].adv); \
            tsum_ += out->cells[q_].adv; \
        } \
        printf(" sum=%d\n", tsum_); \
    } while (0)
#else
#define TE_EMIT(tag) do { } while (0)
#endif

typedef struct {
    uint32_t off;
    uint32_t cp;
    int16_t  adv;
} te_cell;

typedef struct {
    uint32_t first_off;     /* byte offset of the first character */
    int      x0;            /* pen origin (paragraph indent) */
    int      n;
    te_cell  cells[MAX_LINE];
} te_line;

typedef struct {
    const te_font   *f;
    const te_config *cfg;
    const uint8_t   *text;
    uint32_t         len;
    uint32_t         pos;
    int              first_in_para;
    int              indent_px;
    int              started;   /* a line is in progress */
    int              x;
    int              n;
    int              line_indent;
    te_cell          cells[MAX_LINE];
} te_iter;

static int is_nostart(uint32_t cp)
{
    switch (cp) {
    case 0x3001: case 0x3002:
    case 0xFF0C: case 0xFF0E: case 0xFF1B:
    case 0xFF1A: case 0xFF1F: case 0xFF01:
    case 0x300D: case 0x300F: case 0x3009: case 0x300B:
    case 0x3011: case 0x3015:
    case 0x201D: case 0x2019:
    case 0x00B7: case 0x2026: case 0x2014:
        return 1;
    default:
        return 0;
    }
}

static int is_noend(uint32_t cp)
{
    switch (cp) {
    case 0xFF08: case 0x300E: case 0x300A: case 0x300C:
    case 0x3010: case 0x3014:
    case 0x201C: case 0x2018:
        return 1;
    default:
        return 0;
    }
}

uint32_t te_utf8_decode(const uint8_t *s, uint32_t avail, uint32_t *consumed)
{
    uint8_t c = s[0];
    *consumed = 1;

    if (c < 0x80)
        return c;
    if ((c & 0xE0) == 0xC0 && avail >= 2 && (s[1] & 0xC0) == 0x80) {
        *consumed = 2;
        return ((uint32_t)(c & 0x1F) << 6) | (s[1] & 0x3F);
    }
    if ((c & 0xF0) == 0xE0 && avail >= 3 && (s[1] & 0xC0) == 0x80 && (s[2] & 0xC0) == 0x80) {
        *consumed = 3;
        return ((uint32_t)(c & 0x0F) << 12) | ((uint32_t)(s[1] & 0x3F) << 6) | (s[2] & 0x3F);
    }
    if ((c & 0xF8) == 0xF0 && avail >= 4 && (s[1] & 0xC0) == 0x80 &&
        (s[2] & 0xC0) == 0x80 && (s[3] & 0xC0) == 0x80) {
        *consumed = 4;
        return ((uint32_t)(c & 0x07) << 18) | ((uint32_t)(s[1] & 0x3F) << 12) |
               ((uint32_t)(s[2] & 0x3F) << 6) | (s[3] & 0x3F);
    }
    return 0xFFFD;
}

int32_t te_glyph_index(const te_font *f, uint32_t cp)
{
    uint32_t lo = 0, hi = f->glyph_count;

    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2;
        uint32_t v = f->cmap[mid];
        if (v == cp)
            return (int32_t)mid;
        if (v < cp)
            lo = mid + 1;
        else
            hi = mid;
    }
    return -1;
}

uint16_t te_advance(const te_font *f, uint32_t cp)
{
    int32_t i = te_glyph_index(f, cp);

    if (i < 0)
        i = te_glyph_index(f, 0x25A1);
    if (i < 0)
        return f->width;
    return f->advance[i] ? f->advance[i] : f->width;
}

static void iter_init(te_iter *it, const te_font *f, const te_config *cfg,
                      const uint8_t *text, uint32_t len, uint32_t pos)
{
    it->f = f;
    it->cfg = cfg;
    it->text = text;
    it->len = len;
    it->pos = pos;
    it->first_in_para = 1;
    it->indent_px = cfg->paragraph_indent ? cfg->paragraph_indent * cfg->font_width : 0;
    it->started = 0;
    it->x = 0;
    it->n = 0;
    it->line_indent = 0;
}

/*
 * Produce the next laid-out line. Returns 1 on success, 0 at end of text.
 * A blank line (consecutive newlines) is reported as a line with n == 0 so the
 * caller can keep the paragraph spacing.
 */
static int te_next_line(te_iter *it, te_line *out)
{
    while (it->pos < it->len) {
        uint32_t used;
        uint32_t cp = te_utf8_decode(it->text + it->pos, it->len - it->pos, &used);

        if (cp == '\n' || cp == '\r') {
            it->pos += used;
            if (it->started) {
                out->first_off = it->cells[0].off;
                out->x0 = it->line_indent;
                out->n = it->n;
                for (int k = 0; k < it->n; k++)
                    out->cells[k] = it->cells[k];
                it->started = 0;
                it->n = 0;
                it->x = 0;
                it->line_indent = 0;
                it->first_in_para = 1;
                TE_EMIT("nl");
                return 1;
            }
            it->first_in_para = 1;
            continue;                    /* swallow the newline itself */
        }

        {
            int adv = te_advance(it->f, cp);

            if (!it->started) {
                it->started = 1;
                it->first_in_para = 0;
                it->x = it->indent_px;
                it->n = 0;
                it->line_indent = it->indent_px;
            }

            if (it->x + adv > it->cfg->screen_width && it->n > 0) {
#ifdef TE_DEBUG_LINES
                {
                    extern int printf(const char *, ...);
                    printf("WRAPTRIG pos=%u x=%d adv=%d width=%d n=%d\n",
                           it->pos, it->x, adv, it->cfg->screen_width, it->n);
                }
#endif
                /* the line is full: move a suffix onto the next line until no
                 * closing mark starts it and no opening mark ends it */
#ifdef TE_STATIC_STATE
                static te_cell carry[MAX_LINE];
#else
                te_cell carry[MAX_LINE];
#endif
                int carry_n = 1;

                carry[0].off = it->pos;
                carry[0].cp = cp;
                carry[0].adv = (int16_t)adv;

                while (it->n > 0) {
                    uint32_t lead = carry[0].cp;
                    uint32_t tail = it->cells[it->n - 1].cp;

                    if (!it->cfg->punctuation_rule)
                        break;
                    if (!is_nostart(lead) && !is_noend(tail))
                        break;

                    for (int k = carry_n; k > 0; k--)
                        carry[k] = carry[k - 1];
                    carry[0] = it->cells[--it->n];
                    carry_n++;
                }

                out->first_off = it->cells[0].off;
                out->x0 = it->line_indent;
                out->n = it->n;
                for (int k = 0; k < it->n; k++)
                    out->cells[k] = it->cells[k];

                /* the carried cells become the start of the next line */
                for (int k = 0; k < carry_n; k++)
                    it->cells[k] = carry[k];
                it->n = carry_n;
                it->x = 0;
                for (int k = 0; k < carry_n; k++)
                    it->x += carry[k].adv;
                it->line_indent = 0;
                it->pos += used;
                TE_EMIT("wrap");
                return 1;
            }

            it->cells[it->n].off = it->pos;
            it->cells[it->n].cp = cp;
            it->cells[it->n].adv = (int16_t)adv;
            it->n++;
            it->x += adv;
            it->pos += used;

            if (it->n >= MAX_LINE) {
                out->first_off = it->cells[0].off;
                out->x0 = it->line_indent;
                out->n = it->n;
                for (int k = 0; k < it->n; k++)
                    out->cells[k] = it->cells[k];
                it->n = 0;
                it->x = 0;
                it->started = 0;
                it->line_indent = 0;
                TE_EMIT("max");
                return 1;
            }
        }
    }

    if (it->started && it->n > 0) {
        out->first_off = it->cells[0].off;
        out->x0 = it->line_indent;
        out->n = it->n;
        for (int k = 0; k < it->n; k++)
            out->cells[k] = it->cells[k];
        it->started = 0;
        it->n = 0;
        it->x = 0;
        it->line_indent = 0;
        TE_EMIT("eof");
        return 1;
    }
    return 0;
}

uint32_t te_paginate(const te_font *f, const te_config *cfg,
                     const uint8_t *text, uint32_t len,
                     uint32_t *pages, uint32_t max_pages)
{
#ifdef TE_STATIC_STATE
    static te_iter it;
    static te_line line;
#else
    te_iter it;
    te_line line;
#endif
    uint32_t npages = 0;
    int per_page, on_page;

    if (max_pages == 0)
        return 0;

    pages[npages++] = 0;
    if (len == 0)
        return 1;

    per_page = cfg->font_height
        ? (int)(cfg->screen_height / (cfg->font_height + cfg->line_spacing))
        : 1;
    if (per_page < 1)
        per_page = 1;

    iter_init(&it, f, cfg, text, len, 0);
    on_page = 0;

    while (te_next_line(&it, &line)) {
        if (on_page == per_page) {
            if (npages < max_pages)
                pages[npages++] = line.first_off;
            on_page = 0;
        }
        on_page++;
    }
    return npages;
}

static void blit(const te_font *f, const te_config *cfg, uint8_t *fb, uint16_t stride,
                 int x, int y, uint32_t cp)
{
    int32_t gi = te_glyph_index(f, cp);
    uint16_t gw = f->width, gh = f->height;
    uint16_t bpr = (uint16_t)((gw + 7) / 8);
    const uint8_t *bm;

    if (gi < 0)
        gi = te_glyph_index(f, 0x25A1);
    if (gi < 0)
        return;

    bm = f->bitmaps + (uint32_t)gi * bpr * gh;

    for (int py = 0; py < gh; py++) {
        int yy = y + py;
        const uint8_t *row = bm + (uint32_t)py * bpr;

        if (yy < 0 || yy >= cfg->screen_height)
            continue;
        for (int px = 0; px < gw; px++) {
            int xx = x + px;

            if (xx < 0 || xx >= cfg->screen_width)
                continue;
            if (row[px >> 3] & (0x80 >> (px & 7)))
                fb[(uint32_t)yy * stride + (xx >> 3)] |= (uint8_t)(0x80 >> (xx & 7));
        }
    }
}

void te_render_page(const te_font *f, const te_config *cfg,
                    const uint8_t *text, uint32_t len, uint32_t page_start,
                    uint8_t *fb, uint16_t stride)
{
#ifdef TE_STATIC_STATE
    static te_iter it;
    static te_line line;
#else
    te_iter it;
    te_line line;
#endif
    int per_page, drawn = 0, y = 0, line_h = cfg->font_height + cfg->line_spacing;

    for (uint32_t i = 0; i < (uint32_t)stride * cfg->screen_height; i++)
        fb[i] = 0;

    if (len == 0 || page_start > len)
        return;

    per_page = cfg->font_height
        ? (int)(cfg->screen_height / (cfg->font_height + cfg->line_spacing))
        : 1;
    if (per_page < 1)
        per_page = 1;

    iter_init(&it, f, cfg, text, len, page_start);

    while (drawn < per_page && te_next_line(&it, &line)) {
        int x = line.x0;

        for (int k = 0; k < line.n; k++) {
            blit(f, cfg, fb, stride, x, y, line.cells[k].cp);
            x += line.cells[k].adv;
        }
        y += line_h;
        drawn++;
    }
}