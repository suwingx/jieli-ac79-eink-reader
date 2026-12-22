/*
 * Navigation overlay for the text reader: a small menu opened by long-pressing
 * the big round key. It lists bookmarks, a jump-to-page entry, and "save current
 * page". Pure logic + rendering; the caller owns keys, flash and the panel.
 *
 * Page numbers shown to the user are 1-based; internally everything is a 0-based
 * page index / UTF-8 byte offset, consistent with text_view.
 */
#ifndef NAV_H
#define NAV_H

#include <stdint.h>
#include "text_engine.h"

#define NAV_MAX_BM      8
#define NAV_BM_EMPTY    0xFFFFFFFFu

#define NAV_ACT_NONE    0
#define NAV_ACT_EXIT    1   /* return to reading */
#define NAV_ACT_JUMP    2   /* jump to nav.target_page (0-based) */
#define NAV_ACT_SAVE    3   /* save current page as a bookmark */

typedef struct {
    const te_font *font;
    uint32_t page_count;
    uint32_t cur_page;              /* 0-based, where we are reading */
    uint32_t bm[NAV_MAX_BM];        /* bookmarked page indices, NAV_BM_EMPTY=empty */
    int      mode;                  /* 0 = list, 1 = page-number entry */
    int      cursor;                /* selected list row */
    uint32_t entry_page;            /* 0-based page being typed in mode 1 */
    uint32_t target_page;           /* set when returning NAV_ACT_JUMP */
} nav_state;

void nav_init(nav_state *n, const te_font *f, uint32_t page_count, uint32_t cur_page);

/* Render the menu into fb (264x176, stride 33). */
void nav_render(const nav_state *n, uint8_t *fb, uint16_t stride);

/* Feed a debounced key-press event (HK_* bit) and the currently-held mask.
 * Returns a NAV_ACT_*; on NAV_ACT_JUMP, n->target_page is set. */
int nav_key(nav_state *n, unsigned ev, unsigned held);

/* Bookmark persistence: one 4KB sector, magic + count + indices. */
int  nav_bm_load(nav_state *n, uint32_t flash_addr);
int  nav_bm_save(const nav_state *n, uint32_t flash_addr);

#endif