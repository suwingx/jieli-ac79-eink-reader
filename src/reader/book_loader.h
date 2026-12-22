/*
 * Book loader: pulls the book text and the font out of flash into SDRAM once,
 * validates both, and hands the engine a plain in-RAM view.
 *
 * Design rules that matter later:
 *   - the loader never allocates; every destination is an explicit address;
 *   - after book_load() returns 0, nothing touches flash again for reading;
 *   - a failed validation must not leave the caller able to paginate: the
 *     handle is only filled on success;
 *   - every range is checked against the frozen memory map below, because a
 *     bad length on flash would otherwise scribble over code or the page table.
 */
#ifndef BOOK_LOADER_H
#define BOOK_LOADER_H

#include <stdint.h>

#include "text_engine.h"

/* --- frozen memory map -----------------------------------------------------
 * Measured .bss end is 0x043944F8 for the current engine; keep every buffer
 * above the page table so adding loader code cannot collide with either.
 */
#define BL_CODE_LIMIT     0x043A0000u   /* nothing may be placed below this  */
#define BL_PAGE_TABLE     0x043C0000u   /* page table, 20 KiB reserved        */
#define BL_PAGE_TABLE_SZ  0x00005000u
#define BL_FONT_BASE      0x04400000u   /* font image, up to 512 KiB          */
#define BL_FONT_MAX       0x00080000u
#define BL_TEXT_BASE      0x04480000u   /* book text, up to 1 MiB             */
#define BL_TEXT_MAX       0x00100000u

#define BL_CHUNK          8192u         /* flash read granularity             */

/* error codes */
#define BL_OK              0
#define BL_E_ARG          -1
#define BL_E_RANGE        -2   /* destination overlaps code / page table / other buffer */
#define BL_E_TOO_BIG      -3
#define BL_E_READ         -4   /* the read callback failed */
#define BL_E_FONT_MAGIC   -5
#define BL_E_FONT_GEOM    -6
#define BL_E_FONT_RANGE   -7   /* a table points outside the image */
#define BL_E_FONT_CMAP    -8   /* cmap is not strictly ascending */
#define BL_E_VERIFY       -9   /* readback did not match what we loaded */
#define BL_E_VERSION     -10
#define BL_E_CRC         -11   /* content does not match the CRC recorded for it */

typedef int (*bl_read_fn)(void *ctx, uint32_t addr, void *dst, uint32_t len);

typedef struct {
    uint32_t text_flash_addr;
    uint32_t text_size;
    uint32_t text_sdram;
    uint32_t font_flash_addr;
    uint32_t font_size;
    uint32_t font_sdram;
    uint32_t layout_version;    /* must match TE_LAYOUT_VERSION */
    uint32_t expect_font_crc;   /* 0 = do not check; otherwise compare after load */
    uint32_t expect_text_crc;
    uint8_t  verify_readback;   /* 1 = re-read flash and compare byte by byte */
    /* 0 means "use the frozen constant above"; the host tests override these so
     * the same code can run against ordinary buffers. */
    uint32_t code_limit;
    uint32_t page_table;
    uint32_t page_table_size;
} bl_request;

typedef struct {
    const uint8_t *text;
    uint32_t       text_len;
    te_font        font;
    uint32_t       font_crc32;
    uint32_t       text_crc32;
    uint32_t       glyph_count;
    uint32_t       bytes_read;
    uint32_t       verify_mismatches;
} book_handle;

uint32_t bl_crc32(const void *data, uint32_t len);

/* Load, validate and populate *out. Returns BL_OK or a negative code. */
int book_load(bl_read_fn read, void *ctx, const bl_request *req, book_handle *out);

/* Load and validate just the font image (the text comes from a decompressed
 * volume instead of a raw flash range). */
int book_load_font(bl_read_fn read, void *ctx, uint32_t font_flash, uint32_t font_size,
                   uint32_t font_sdram, uint32_t expect_crc, te_font *out);

#endif