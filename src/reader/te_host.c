/*
 * Host test driver for the text engine.
 *
 *   te_host <font16.bin> <book.txt> <outdir>
 *
 * Writes <outdir>/offsets.txt (one decimal page start byte per line) and
 * <outdir>/page_N.pbm for every page, so the C layout can be compared byte for
 * byte against the Python reference and against a renderer of our choice.
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "text_engine.h"

#define SCREEN_W 264
#define SCREEN_H 176
#define FONT_W   16
#define FONT_H   16
#define MAX_PAGES 20000

static uint8_t *read_all(const char *path, size_t *out_len)
{
    FILE *fp = fopen(path, "rb");
    uint8_t *buf;
    long n;

    if (!fp) {
        fprintf(stderr, "cannot open %s\n", path);
        return NULL;
    }
    fseek(fp, 0, SEEK_END);
    n = ftell(fp);
    fseek(fp, 0, SEEK_SET);
    buf = malloc((size_t)n + 1);
    if (!buf) {
        fclose(fp);
        return NULL;
    }
    if (fread(buf, 1, (size_t)n, fp) != (size_t)n) {
        fprintf(stderr, "short read\n");
        free(buf);
        fclose(fp);
        return NULL;
    }
    fclose(fp);
    buf[n] = 0;
    *out_len = (size_t)n;
    return buf;
}

static int load_font(const char *path, te_font *f, uint8_t *blob, size_t cap)
{
    FILE *fp = fopen(path, "rb");
    size_t n;
    const uint8_t *p;
    uint32_t glyphs, bmp_off, cmap_off, cmap_n, adv_off;

    if (!fp) {
        fprintf(stderr, "cannot open %s\n", path);
        return 0;
    }
    n = fread(blob, 1, cap, fp);
    fclose(fp);

    if (n < 0x20 || memcmp(blob, "F16B", 4) != 0) {
        fprintf(stderr, "bad font magic\n");
        return 0;
    }
    p = blob + 4;
    f->width = (uint16_t)(p[0] | (p[1] << 8));
    f->height = (uint16_t)(p[2] | (p[3] << 8));
    glyphs = (uint32_t)(p[4] | (p[5] << 8) | (p[6] << 16) | ((uint32_t)p[7] << 24));
    bmp_off = (uint32_t)(p[8] | (p[9] << 8) | (p[10] << 16) | ((uint32_t)p[11] << 24));
    cmap_off = (uint32_t)(p[12] | (p[13] << 8) | (p[14] << 16) | ((uint32_t)p[15] << 24));
    cmap_n = (uint32_t)(p[16] | (p[17] << 8) | (p[18] << 16) | ((uint32_t)p[19] << 24));
    adv_off = (uint32_t)(p[20] | (p[21] << 8) | (p[22] << 16) | ((uint32_t)p[23] << 24));

    f->glyph_count = glyphs;
    f->cmap = (const uint32_t *)(blob + cmap_off);
    f->bitmaps = blob + bmp_off;
    f->advance = blob + adv_off;
    (void)cmap_n;
    return 1;
}

int main(int argc, char **argv)
{
    static uint8_t font_blob[1024 * 1024];
    static uint32_t pages[MAX_PAGES];
    static uint8_t fb[264 * 176 / 8 + 64];
    te_font font;
    te_config cfg;
    uint8_t *text;
    size_t len;
    uint32_t npages, i;
    char path[512];
    FILE *fp;
    clock_t t0;

    if (argc < 4) {
        fprintf(stderr, "usage: %s <font16.bin> <book.txt> <outdir>\n", argv[0]);
        return 2;
    }
    if (!load_font(argv[1], &font, font_blob, sizeof(font_blob)))
        return 3;

    text = read_all(argv[2], &len);
    if (!text)
        return 4;

    cfg.screen_width = SCREEN_W;
    cfg.screen_height = SCREEN_H;
    cfg.font_width = font.width ? font.width : FONT_W;
    cfg.font_height = font.height ? font.height : FONT_H;
    cfg.line_spacing = 0;
    cfg.paragraph_indent = 2;
    cfg.punctuation_rule = 1;

    t0 = clock();
    npages = te_paginate(&font, &cfg, text, (uint32_t)len, pages, MAX_PAGES);
    t0 = clock() - t0;

    printf("layout version : %u\n", TE_LAYOUT_VERSION);
    printf("text bytes     : %lu\n", (unsigned long)len);
    printf("pages          : %u\n", npages);
    printf("index bytes    : %u\n", npages * 4);
    printf("paginate time  : %.3f ms\n", 1000.0 * t0 / CLOCKS_PER_SEC);
    printf("first offsets  :");
    for (i = 0; i < npages && i < 8; i++)
        printf(" %u", pages[i]);
    printf("\nlast offset    : %u\n", npages ? pages[npages - 1] : 0);

    snprintf(path, sizeof(path), "%s/offsets.txt", argv[3]);
    fp = fopen(path, "w");
    if (!fp) {
        fprintf(stderr, "cannot write %s\n", path);
        return 5;
    }
    for (i = 0; i < npages; i++)
        fprintf(fp, "%u\n", pages[i]);
    fclose(fp);

    for (i = 0; i < npages; i++) {
        uint16_t stride = (uint16_t)((SCREEN_W + 7) / 8);
        snprintf(path, sizeof(path), "%s/page_%03u.pbm", argv[3], i + 1);
        fp = fopen(path, "wb");
        if (!fp)
            break;
        te_render_page(&font, &cfg, text, (uint32_t)len, pages[i], fb, stride);
        fprintf(fp, "P4\n%d %d\n", SCREEN_W, SCREEN_H);
        fwrite(fb, 1, (size_t)stride * SCREEN_H, fp);
        fclose(fp);
    }

    free(text);
    return 0;
}