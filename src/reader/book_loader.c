/*
 * Book loader implementation. See book_loader.h for the contract.
 */
#include "book_loader.h"

/* --- CRC32 (IEEE, reflected, no table) ------------------------------------
 * Small enough to keep the firmware honest about checking what it loaded; a
 * 256-entry table would cost 1 KiB of rodata for no real gain at this size.
 */
uint32_t bl_crc32(const void *data, uint32_t len)
{
    const uint8_t *p = (const uint8_t *)data;
    uint32_t crc = 0xFFFFFFFFu;

    for (uint32_t i = 0; i < len; i++) {
        crc ^= p[i];
        for (int b = 0; b < 8; b++)
            crc = (crc >> 1) ^ (0xEDB88320u & (0u - (crc & 1u)));
    }
    return ~crc;
}

static uint32_t rd32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static int range_overlaps(uint32_t a, uint32_t alen, uint32_t b, uint32_t blen)
{
    return a < b + blen && b < a + alen;
}

static int check_layout(const bl_request *r)
{
    uint32_t limit = r->code_limit ? r->code_limit : BL_CODE_LIMIT;
    uint32_t pt = r->page_table ? r->page_table : BL_PAGE_TABLE;
    uint32_t pt_sz = r->page_table ? (r->page_table_size ? r->page_table_size : BL_PAGE_TABLE_SZ) : BL_PAGE_TABLE_SZ;

    if (r->text_size == 0 || r->text_size > BL_TEXT_MAX)
        return BL_E_TOO_BIG;
    if (r->font_size < 32 || r->font_size > BL_FONT_MAX)
        return BL_E_TOO_BIG;

    if (r->text_sdram < limit || r->font_sdram < limit)
        return BL_E_RANGE;
    if (r->text_sdram + r->text_size < r->text_sdram ||
        r->font_sdram + r->font_size < r->font_sdram)
        return BL_E_RANGE;                       /* overflow */

    if (range_overlaps(r->text_sdram, r->text_size, pt, pt_sz))
        return BL_E_RANGE;
    if (range_overlaps(r->font_sdram, r->font_size, pt, pt_sz))
        return BL_E_RANGE;
    if (range_overlaps(r->text_sdram, r->text_size,
                       r->font_sdram, r->font_size))
        return BL_E_RANGE;
    if (r->text_sdram < r->font_sdram + r->font_size &&
        r->font_sdram < r->text_sdram + r->text_size)
        return BL_E_RANGE;
    return BL_OK;
}

/* Copy flash -> SDRAM in chunks, accumulating a CRC, optionally re-reading and
 * comparing. Returns BL_OK or the first failing error.
 */
static int load_range(bl_read_fn read, void *ctx, uint32_t flash_addr,
                      uint8_t *dst, uint32_t len, uint8_t verify, uint32_t expect_crc,
                      uint32_t *crc_out, uint32_t *bytes_out,
                      uint32_t *mismatch_out)
{
    uint32_t done = 0;
    static uint8_t window[BL_CHUNK];

    while (done < len) {
        uint32_t n = len - done;

        if (n > BL_CHUNK)
            n = BL_CHUNK;
        if (read(ctx, flash_addr + done, window, n) != 0)
            return BL_E_READ;
        for (uint32_t i = 0; i < n; i++)
            dst[done + i] = window[i];
        done += n;
    }

    if (bytes_out)
        *bytes_out += done;
    if (crc_out)
        *crc_out = bl_crc32(dst, len);
    if (expect_crc && *crc_out != expect_crc)
        return BL_E_CRC;

    if (verify) {
        uint32_t mism = 0;

        done = 0;
        while (done < len) {
            uint32_t n = len - done;

            if (n > BL_CHUNK)
                n = BL_CHUNK;
            if (read(ctx, flash_addr + done, window, n) != 0)
                return BL_E_READ;
            for (uint32_t i = 0; i < n; i++) {
                if (window[i] != dst[done + i])
                    mism++;
            }
            done += n;
        }
        if (bytes_out)
            *bytes_out += done;
        if (mismatch_out)
            *mismatch_out += mism;
        if (mism)
            return BL_E_VERIFY;
    }
    return BL_OK;
}

static int parse_font(const uint8_t *img, uint32_t size, te_font *f,
                      uint32_t *glyph_count)
{
    uint32_t w, h, n, bmp, cmp_, cn, adv;
    uint32_t bpr, bmp_bytes, adv_bytes;

    if (size < 0x20)
        return BL_E_FONT_MAGIC;
    if (img[0] != 'F' || img[1] != '1' || img[2] != '6' || img[3] != 'B')
        return BL_E_FONT_MAGIC;

    w = (uint32_t)img[4] | ((uint32_t)img[5] << 8);
    h = (uint32_t)img[6] | ((uint32_t)img[7] << 8);
    n = rd32(img + 8);
    bmp = rd32(img + 12);
    cmp_ = rd32(img + 16);
    cn = rd32(img + 20);
    adv = rd32(img + 24);

    if (w == 0 || h == 0 || w > 32 || h > 32 || n == 0 || n != cn)
        return BL_E_FONT_GEOM;

    bpr = (w + 7) / 8;
    bmp_bytes = n * bpr * h;
    adv_bytes = n;

    if (bmp > size || cmp_ > size || adv > size)
        return BL_E_FONT_RANGE;
    if (bmp + bmp_bytes > size || cmp_ + cn * 4u > size || adv + adv_bytes > size)
        return BL_E_FONT_RANGE;

    /* cmap must be strictly ascending: te_glyph_index binary-searches it */
    for (uint32_t i = 1; i < cn; i++) {
        uint32_t prev = rd32(img + cmp_ + (i - 1) * 4);
        uint32_t cur = rd32(img + cmp_ + i * 4);

        if (cur <= prev)
            return BL_E_FONT_CMAP;
        if (cur > 0x10FFFF)
            return BL_E_FONT_CMAP;
    }

    f->width = (uint16_t)w;
    f->height = (uint16_t)h;
    f->glyph_count = n;
    f->bitmaps = img + bmp;
    f->cmap = (const uint32_t *)(img + cmp_);   /* aligned: offsets are 4-byte */
    f->advance = img + adv;
    if (glyph_count)
        *glyph_count = n;
    return BL_OK;
}

int book_load(bl_read_fn read, void *ctx, const bl_request *req, book_handle *out)
{
    int rc;
    uint8_t *text_img;
    uint8_t *font_img;
    book_handle h;

    if (!read || !req || !out)
        return BL_E_ARG;
    if (req->layout_version != TE_LAYOUT_VERSION)
        return BL_E_VERSION;

    rc = check_layout(req);
    if (rc != BL_OK)
        return rc;

    text_img = (uint8_t *)req->text_sdram;
    font_img = (uint8_t *)req->font_sdram;

    h.text = text_img;
    h.text_len = 0;
    h.font_crc32 = 0;
    h.text_crc32 = 0;
    h.glyph_count = 0;
    h.bytes_read = 0;
    h.verify_mismatches = 0;

    rc = load_range(read, ctx, req->font_flash_addr, font_img, req->font_size,
                    req->verify_readback, req->expect_font_crc, &h.font_crc32,
                    &h.bytes_read, &h.verify_mismatches);
    if (rc != BL_OK)
        return rc;

    rc = parse_font(font_img, req->font_size, &h.font, &h.glyph_count);
    if (rc != BL_OK)
        return rc;

    rc = load_range(read, ctx, req->text_flash_addr, text_img, req->text_size,
                    req->verify_readback, req->expect_text_crc, &h.text_crc32,
                    &h.bytes_read, &h.verify_mismatches);
    if (rc != BL_OK)
        return rc;

    h.text_len = req->text_size;
    *out = h;
    return BL_OK;
}

/* Font-only load: same validation as book_load, no text range. */
int book_load_font(bl_read_fn read, void *ctx, uint32_t font_flash, uint32_t font_size,
                   uint32_t font_sdram, uint32_t expect_crc, te_font *out)
{
    uint8_t *img;
    uint32_t crc = 0, bytes = 0, mism = 0;
    uint32_t glyphs = 0;
    int rc;

    if (!read || !out || !font_sdram)
        return BL_E_ARG;
    if (font_size < 32 || font_size > BL_FONT_MAX)
        return BL_E_TOO_BIG;

    img = (uint8_t *)font_sdram;
    rc = load_range(read, ctx, font_flash, img, font_size, 0, expect_crc,
                    &crc, &bytes, &mism);
    if (rc != BL_OK)
        return rc;
    return parse_font(img, font_size, out, &glyphs);
}
