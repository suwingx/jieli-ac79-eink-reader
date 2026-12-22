/*
 * Small drawing helpers for menus / overlays, built on the loaded font.
 * Deliberately separate from text_engine's page layout: this draws arbitrary
 * strings at a pixel position, it does not re-flow or paginate anything.
 */
#ifndef NAV_DRAW_H
#define NAV_DRAW_H

#include <stdint.h>
#include "text_engine.h"

/* Draw one UTF-8 string with top-left at (x,y). Returns pen x after the string.
 * Missing glyphs fall back to the box. 1 = black, MSB-first, given stride. */
int nav_draw_str(const te_font *f, uint8_t *fb, uint16_t stride,
                 int x, int y, const char *s, int black);

/* Width in pixels of a UTF-8 string. */
int nav_str_width(const te_font *f, const char *s);

/* Fill a rect (black=1 sets, 0 clears). */
void nav_fill(uint8_t *fb, uint16_t stride, int x, int y, int w, int h, int black);

/* Format helpers (no libc): write decimal into buf, return length. */
int nav_itoa(uint32_t v, char *buf);

#endif