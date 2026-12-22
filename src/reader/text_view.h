/*
 * text_view: the thin layer between a loaded book and the panel.
 *
 * It owns exactly three things - the page table, the layout config, and the
 * mapping between a page number and a UTF-8 byte offset. It knows nothing about
 * flash (the loader already put the text in SDRAM) and nothing about the panel
 * (epd_full/epd_partial take the same 1bpp frame this produces).
 *
 * Not reentrant, by design: the engine underneath is built with
 * TE_STATIC_STATE, so there is one footer of layout state in the whole system.
 */
#ifndef TEXT_VIEW_H
#define TEXT_VIEW_H

#include <stdint.h>

#include "book_loader.h"
#include "text_engine.h"

#define TV_SCREEN_W   264
#define TV_SCREEN_H   176
#define TV_STRIDE     ((TV_SCREEN_W + 7) / 8)     /* 33 bytes per row */
#define TV_FB_BYTES   (TV_STRIDE * TV_SCREEN_H)   /* 5,808 bytes */

/* page table capacity is derived from the frozen map, never hardcoded */
#define TV_PAGE_CAPACITY ((BL_FONT_BASE - BL_PAGE_TABLE) / 4u)

#define TV_PAGE_INVALID 0xFFFFFFFFu

#define TV_OK             0
#define TV_E_ARG         -1
#define TV_E_PAGES       -2   /* pagination produced no page */
#define TV_E_TOO_MANY    -3   /* page table would overflow the reserved range */

typedef struct {
    const book_handle *book;
    te_config          cfg;
    uint32_t          *pages;      /* NULL = use the fixed address BL_PAGE_TABLE */
    uint32_t           page_count;
} text_view;

/* Build the page table. On failure *tv is left untouched. */
int tv_open(text_view *tv, const book_handle *b);

/* Render page [0, page_count) into a TV_FB_BYTES buffer (1 = black, MSB first). */
int tv_render(text_view *tv, uint32_t page, uint8_t *fb);

/* Largest n with pages[n] <= byte_off. Returns TV_PAGE_INVALID on a bad view or
 * an offset past the end of the text. byte_off == text_len maps to the last page. */
uint32_t tv_page_of_offset(const text_view *tv, uint32_t byte_off);

/* Clear the view. The page table lives at a fixed address and is not released. */
void tv_close(text_view *tv);

#endif