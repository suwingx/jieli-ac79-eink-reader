#include "lz4dec.h"

#define WIN 4096

/* --- flash-backed input window ------------------------------------------- */
typedef struct {
    lz4_read_fn fn;
    uint32_t    base;      /* flash address of stream start */
    uint32_t    len;       /* stream length */
    uint32_t    pos;       /* next byte index in the stream */
    uint32_t    win_start; /* stream offset of win[0] */
    uint32_t    win_len;
    uint8_t     win[WIN];
} lz4_in;

static int in_refill(lz4_in *s)
{
    uint32_t left = s->len - s->pos;
    uint32_t n = left < WIN ? left : WIN;

    if (n == 0)
        return -1;
    if (s->fn(s->base + s->pos, s->win, n))
        return -1;
    s->win_start = s->pos;
    s->win_len = n;
    return 0;
}

static int in_byte(lz4_in *s)         /* returns 0..255, or -1 */
{
    if (s->pos >= s->len)
        return -1;
    if (s->pos < s->win_start || s->pos >= s->win_start + s->win_len) {
        if (in_refill(s))
            return -1;
    }
    return s->win[s->pos++ - s->win_start];
}

int lz4_flash_decompress(lz4_read_fn read_fn, uint32_t flash_addr,
                         uint32_t comp_len, uint8_t *dst, uint32_t dst_cap)
{
    lz4_in s;
    uint32_t op = 0;

    s.fn = read_fn;
    s.base = flash_addr;
    s.len = comp_len;
    s.pos = 0;
    s.win_start = 0;
    s.win_len = 0;

    while (s.pos < s.len) {
        int token = in_byte(&s);
        if (token < 0)
            return -1;
        uint32_t lit = (uint32_t)token >> 4;

        if (lit == 15) {
            int b;
            do {
                b = in_byte(&s);
                if (b < 0)
                    return -1;
                lit += (uint32_t)b;
            } while (b == 255);
        }
        if (op + lit > dst_cap || s.pos + lit > s.len)
            return -1;
        for (uint32_t i = 0; i < lit; i++)
            dst[op++] = (uint8_t)in_byte(&s);

        if (s.pos >= s.len)
            break;

        int lo = in_byte(&s);
        int hi = in_byte(&s);
        if (lo < 0 || hi < 0)
            return -1;
        uint32_t off = (uint32_t)lo | ((uint32_t)hi << 8);
        if (off == 0 || off > op)
            return -1;

        uint32_t mlen = (uint32_t)token & 0x0F;
        if (mlen == 15) {
            int b;
            do {
                b = in_byte(&s);
                if (b < 0)
                    return -1;
                mlen += (uint32_t)b;
            } while (b == 255);
        }
        mlen += 4;
        if (op + mlen > dst_cap)
            return -1;
        for (uint32_t i = 0; i < mlen; i++)
            dst[op + i] = dst[op - off + i];
        op += mlen;
    }
    return (int)op;
}

/* --- plain buffer version (host tests) ----------------------------------- */
int lz4_block_decompress(const uint8_t *src, uint32_t src_len,
                         uint8_t *dst, uint32_t dst_cap)
{
    uint32_t ip = 0, op = 0;

    while (ip < src_len) {
        uint32_t token = src[ip++];
        uint32_t lit = token >> 4;

        if (lit == 15) {
            uint32_t b;
            do {
                if (ip >= src_len)
                    return -1;
                b = src[ip++];
                lit += b;
            } while (b == 255);
        }
        if (ip + lit > src_len || op + lit > dst_cap)
            return -1;
        for (uint32_t i = 0; i < lit; i++)
            dst[op + i] = src[ip + i];
        ip += lit;
        op += lit;

        if (ip >= src_len)
            break;
        if (ip + 2 > src_len)
            return -1;
        uint32_t off = (uint32_t)src[ip] | ((uint32_t)src[ip + 1] << 8);
        ip += 2;
        if (off == 0 || off > op)
            return -1;

        uint32_t mlen = token & 0x0F;
        if (mlen == 15) {
            uint32_t b;
            do {
                if (ip >= src_len)
                    return -1;
                b = src[ip++];
                mlen += b;
            } while (b == 255);
        }
        mlen += 4;
        if (op + mlen > dst_cap)
            return -1;
        for (uint32_t i = 0; i < mlen; i++)
            dst[op + i] = dst[op - off + i];
        op += mlen;
    }
    return (int)op;
}