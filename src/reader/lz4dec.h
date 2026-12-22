/*
 * LZ4 block decoder: both a buffer-to-buffer version and a flash-streaming one.
 *
 * The streaming variant matters because the compressed volume (~2.4 MB) plus the
 * decompressed text (~3.7 MB) would not both fit in the 8 MB SDRAM. It pulls the
 * input through a small window instead of reading the whole thing first.
 */
#ifndef LZ4DEC_H
#define LZ4DEC_H

#include <stdint.h>

/* src in RAM -> dst. Returns bytes written, or -1. */
int lz4_block_decompress(const uint8_t *src, uint32_t src_len,
                         uint8_t *dst, uint32_t dst_cap);

/* SPI flash -> RAM, reading the compressed stream through a small window.
 * read_fn must return 0 on success. Returns bytes written, or -1. */
typedef int (*lz4_read_fn)(uint32_t addr, void *dst, uint32_t len);

int lz4_flash_decompress(lz4_read_fn read_fn, uint32_t flash_addr,
                         uint32_t comp_len, uint8_t *dst, uint32_t dst_cap);

#endif