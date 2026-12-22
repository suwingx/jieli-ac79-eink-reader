/*
 * Chapter index ("目录") for the volume reader.
 *
 * The text carries its own structure: every chapter starts a line with 第...章.
 * Scanning the decompressed volume once gives offsets and title lengths, which is
 * enough to draw a list and to jump straight to a chapter's page through
 * tv_page_of_offset - no page-number arithmetic for the reader.
 */
#ifndef TOC_H
#define TOC_H

#include <stdint.h>
#include "text_engine.h"

#define TOC_MAX 900

typedef struct {
    const uint8_t *text;
    uint32_t       text_len;
    int            count;
    uint32_t       off[TOC_MAX];    /* byte offset of the 第 in 第N章 */
    uint16_t       hlen[TOC_MAX];   /* heading length in bytes, no newline */
} toc_index;

/* Scan the volume for chapter headings. Returns the number found (0 = none). */
int toc_build(toc_index *t, const uint8_t *text, uint32_t len);

/* Which chapter contains byte offset off (index of the last heading <= off). */
int toc_find(const toc_index *t, uint32_t off);

/* Draw the list. cursor = selected chapter, top = first visible chapter. */
void toc_render(const toc_index *t, const te_font *f, int cursor, int top,
                uint8_t *fb, uint16_t stride);

/* Returns 1 = chosen, -1 = cancelled, 0 = still browsing. */
int toc_key(const toc_index *t, int *cursor, int *top, unsigned ev, unsigned held);

#endif