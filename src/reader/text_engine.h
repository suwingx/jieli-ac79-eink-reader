/*
 * Text layout core shared by the host tests and the Ace-1S firmware.
 *
 * Everything here works on UTF-8 bytes and never on character indices: the page
 * table stores byte offsets, so a bookmark or a chapter entry stays valid no
 * matter how the text is re-flowed later.
 *
 * No libc, no allocation, no floating point. The caller owns every buffer.
 */
#ifndef TEXT_ENGINE_H
#define TEXT_ENGINE_H

#include <stdint.h>

/* Bump when a layout rule or the screen geometry changes: a page table built
 * under a different version is not interchangeable with the current one. */
#define TE_LAYOUT_VERSION 1u

typedef struct {
    uint16_t screen_width;
    uint16_t screen_height;
    uint16_t font_width;
    uint16_t font_height;
    uint16_t line_spacing;      /* extra pixels between baselines, 0 = none */
    uint8_t  paragraph_indent;  /* in cells (ideographic spaces), 0 = none */
    uint8_t  punctuation_rule;  /* 1 = kinsoku (no mark starts / opens end a line) */
} te_config;

typedef struct {
    const uint8_t  *bitmaps;    /* glyph_count * ((width + 7) / 8) * height */
    const uint32_t *cmap;       /* ascending codepoints, index == glyph index */
    const uint8_t  *advance;    /* glyph_count bytes, pixels per glyph */
    uint32_t glyph_count;
    uint16_t width;
    uint16_t height;
} te_font;

/* Decode one UTF-8 sequence. Returns the codepoint and stores the byte count in
 * *consumed (always >= 1; invalid input yields 0xFFFD and consumes 1 byte). */
uint32_t te_utf8_decode(const uint8_t *s, uint32_t avail, uint32_t *consumed);

/* Glyph index for a codepoint, or -1. */
int32_t te_glyph_index(const te_font *f, uint32_t cp);

/* Advance in pixels for a codepoint (falls back to the box glyph). */
uint16_t te_advance(const te_font *f, uint32_t cp);

/*
 * Build the page table. pages[] receives one UTF-8 byte offset per page, in
 * ascending order; the first entry is always 0. Returns the page count.
 *
 * Empty input yields exactly one page (offset 0), never two.
 * Multi-byte characters are never split: offsets always land on a sequence
 * boundary.
 */
uint32_t te_paginate(const te_font *f, const te_config *cfg,
                     const uint8_t *text, uint32_t len,
                     uint32_t *pages, uint32_t max_pages);

/*
 * Render one page into a 1-bit framebuffer (1 = black, rows MSB first).
 * fb must hold stride * screen_height bytes. Text is laid out from page_start
 * using the same rules as te_paginate, so the result matches the page table.
 */
void te_render_page(const te_font *f, const te_config *cfg,
                    const uint8_t *text, uint32_t len, uint32_t page_start,
                    uint8_t *fb, uint16_t stride);

#endif