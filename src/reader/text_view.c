/*
 * text_view implementation. See text_view.h.
 */
#include "text_view.h"

static void fill_config(te_config *cfg, const te_font *f)
{
    cfg->screen_width = TV_SCREEN_W;
    cfg->screen_height = TV_SCREEN_H;
    cfg->font_width = f->width;
    cfg->font_height = f->height;
    cfg->line_spacing = 0;
    cfg->paragraph_indent = 2;
    cfg->punctuation_rule = 1;
}

int tv_open(text_view *tv, const book_handle *b)
{
    text_view tmp;
    te_config cfg;
    uint32_t *table;
    uint32_t n;

    if (!tv || !b || !b->text || !b->font.bitmaps || b->font.glyph_count == 0)
        return TV_E_ARG;

    table = tv->pages ? tv->pages : (uint32_t *)BL_PAGE_TABLE;
    if (!table)
        return TV_E_ARG;

    fill_config(&cfg, &b->font);

    n = te_paginate(&b->font, &cfg, b->text, b->text_len, table, TV_PAGE_CAPACITY);
    if (n == 0)
        return TV_E_PAGES;
    /* te_paginate stops silently at the cap, so a full table means the book was
     * not fully paginated. Reject instead of handing back a truncated index. */
    if (n >= TV_PAGE_CAPACITY)
        return TV_E_TOO_MANY;

    /* commit only after everything succeeded */
    tmp.book = b;
    tmp.cfg = cfg;
    tmp.pages = table;
    tmp.page_count = n;

    *tv = tmp;
    return TV_OK;
}

int tv_render(text_view *tv, uint32_t page, uint8_t *fb)
{
    if (!tv || !tv->book || !tv->pages || !fb || tv->page_count == 0)
        return TV_E_ARG;
    if (page >= tv->page_count)
        return TV_E_ARG;

    te_render_page(&tv->book->font, &tv->cfg, tv->book->text, tv->book->text_len,
                   tv->pages[page], fb, TV_STRIDE);
    return TV_OK;
}

uint32_t tv_page_of_offset(const text_view *tv, uint32_t byte_off)
{
    uint32_t lo, hi, best;

    if (!tv || !tv->book || !tv->pages || tv->page_count == 0)
        return TV_PAGE_INVALID;
    if (byte_off > tv->book->text_len)
        return TV_PAGE_INVALID;

    /* last index whose start offset is <= byte_off */
    lo = 0;
    hi = tv->page_count - 1;
    best = 0;
    while (lo <= hi) {
        uint32_t mid = lo + (hi - lo) / 2;

        if (tv->pages[mid] <= byte_off) {
            best = mid;
            lo = mid + 1;
        } else {
            if (mid == 0)
                break;
            hi = mid - 1;
        }
    }
    return best;
}

void tv_close(text_view *tv)
{
    if (!tv)
        return;
    tv->book = 0;
    tv->pages = 0;
    tv->page_count = 0;
    tv->cfg.screen_width = 0;
    tv->cfg.screen_height = 0;
}