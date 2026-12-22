/*
 * Reader injected into the stock Ace-1S firmware (bank 2).
 *
 * Placement: crt0 clears ~2 MB of SDRAM (0x41954E0..0x437651C) before calling
 * into the application, so the reader lives at 0x4380000 and the embedded pages
 * at 0x43A0000 - above that window.
 *
 * Hand-back: the displaced stock init is the LAST thing this function does, as a
 * tail call, so it returns straight to crt0 carrying its own r0 - the stock boot
 * then continues exactly as it would have.
 *
 * Mode selection at boot:
 *   hold the small round key -> stock word-learning application
 *   otherwise                -> resume at the saved page and enter the reader
 *
 * Keys in the reader:
 *   right/down            next page
 *   left/up               previous page
 *   right/down held >0.6s jump 40 pages forward, repeating
 *   left/up   held >0.6s  jump 40 pages back, repeating
 *   big round             full refresh (clears ghosting)
 *   small round           save the position and hand back to the stock app
 *
 * The position is kept in SPI NOR: four sectors used as a ring, see flash_wr.c.
 */
#include <string.h>
#include "epd_ssd1680.h"
#include "fb.h"
#include "hal.h"
#include "flash_wr.h"
#include "pages.h"

static int cur;
static int partials;
static int saved_page = -1;
static int save_enabled;    /* set to 1 right after bss_clear() */

/* The page images live in flash (the bank1 slot has no room to carry 2.9 MB of
 * frames inside the app), so each page is copied into this buffer on demand.
 * The copy goes through the SFC's memory-mapped window rather than the bit-bang
 * SPI path: taking the flash bus over for every page turn leaves the part in a
 * mode the stock application cannot read from, and reading through the mapping
 * touches no flash controller state at all. */
static uint8_t frame[FB_BYTES];

/* Provided by reader.ld; the region is 4-byte aligned on both ends. */
extern uint32_t __bss_start[];
extern uint32_t __bss_end[];

static void bss_clear(void)
{
    volatile uint32_t *p;

    for (p = __bss_start; p < __bss_end; ++p)
        *p = 0;
}

#ifdef DIAG_OVERLAY
/* Diagnostic build: the first frame carries what the SFC/SPI registers looked
 * like when the flash was taken over, encoded as outlined squares so it can be
 * read off the panel without any serial console.
 *   block 0        start marker (always filled)
 *   block 1..4     (SFC_CON >> 8) & 0xF, MSB first   <- the read-mode nibble
 *   block 5        JEDEC id equals C8 40 18
 *   block 6        enter_spi() succeeded
 *   block 7        a progress record was found
 */
static unsigned diag_mode;
static unsigned diag_bits;

static void diag_px(uint8_t *fb, int x, int y, int on)
{
    if (x < 0 || y < 0 || x >= FB_W || y >= FB_H)
        return;
    uint8_t *p = &fb[y * FB_STRIDE + (x >> 3)];
    uint8_t m = (uint8_t)(0x80 >> (x & 7));
    if (on)
        *p |= m;
    else
        *p &= (uint8_t)~m;
}

static void diag_block(uint8_t *fb, int idx, int on)
{
    int x0 = 6 + idx * 22, y0 = 6, s = 16;

    for (int y = -1; y <= s; y++)
        for (int x = -1; x <= s; x++) {
            int edge = (x < 0 || y < 0 || x >= s || y >= s);
            diag_px(fb, x0 + x, y0 + y, edge || on);
        }
}

static void diag_draw(uint8_t *fb)
{
    diag_block(fb, 0, 1);
    for (int i = 0; i < 4; i++)
        diag_block(fb, 1 + i, (diag_mode >> (3 - i)) & 1);
    diag_block(fb, 5, (diag_bits >> 0) & 1);
    diag_block(fb, 6, (diag_bits >> 1) & 1);
    diag_block(fb, 7, (diag_bits >> 2) & 1);
}
#endif

static int show(int partial)
{
    const uint8_t *src;

#ifdef FRAME_BASE
    /* frames are part of this image: they were decompressed straight into SDRAM */
    src = (const uint8_t *)(FRAME_BASE + (unsigned long)cur * FB_BYTES);
#elif defined(FRAME_VIA_SPI)
    /* frames live in flash; pull the page through the bit-bang SPI path */
    if (flash_read(FRAME_FLASH + (unsigned long)cur * FB_BYTES, frame, FB_BYTES))
        return -1;
    src = frame;
#else
    /* frames live in flash; copy through the SFC mapping window (no flash
     * controller state is touched, but the mapping must already be up) */
    src = (const uint8_t *)(SFC_WINDOW + FRAME_FLASH +
                            (unsigned long)cur * FB_BYTES);
#endif

#ifndef FRAME_BASE
    if (src != frame) {
        for (int i = 0; i < FB_BYTES; i++)
            frame[i] = src[i];
        src = frame;
    }
#endif

#ifdef DIAG_OVERLAY
    for (int i = 0; i < FB_BYTES; i++)
        frame[i] = src[i];
    diag_draw(frame);
    src = frame;
#endif

    if (partial)
        epd_partial(src);
    else
        epd_full(src);
    return 0;
}

/* Never let a failed save cost the reader its responsiveness. */
static void save_now(void)
{
    if (!save_enabled)
        return;
    if (progress_save((unsigned)cur) == 0)
        saved_page = cur;
    else
        save_enabled = 0;
}

static int far_from_saved(void)
{
    if (saved_page < 0)
        return 1;
    int d = cur - saved_page;
    return d >= SAVE_STEP || -d >= SAVE_STEP;
}

static void go(int next)
{
    if (next < 0)
        next = 0;
    if (next >= PAGE_COUNT)
        next = PAGE_COUNT - 1;
    if (next == cur)
        return;

    cur = next;
    if (partials >= 20) {
        partials = 0;
        show(0);
    } else {
        partials++;
        show(1);
    }
}

static void reader_loop(void)
{
    int hold = 0;

    for (;;) {
        unsigned keys = hal_keys();
        unsigned ev = hal_key_event();

        if (ev & HK_BACK) {
            save_now();                /* leaving: keep the exact position */
            return;
        }

        if (ev & (HK_OK | HK_POWER)) { /* full refresh, clears ghosting */
            partials = 0;
            show(0);
            hold = 0;
            continue;
        }

        int dir = 0;
        if (keys & (HK_RIGHT | HK_DOWN))
            dir = 1;
        else if (keys & (HK_LEFT | HK_UP))
            dir = -1;

        if (!dir) {
            hold = 0;
            if (!ev)
                hal_delay_ms(10);
            continue;
        }

        /* first press moves one page; holding accelerates to 40-page jumps */
        go(cur + dir);
        hold++;
        hal_delay_ms(10);

        if (hold > HOLD_TENTHS) {
            /* keep stepping in big jumps while the key stays down */
            unsigned guard = 0;
            while ((hal_keys() & (HK_RIGHT | HK_DOWN | HK_LEFT | HK_UP)) && guard < 400) {
                go(cur + dir * JUMP_PAGES);
                hal_delay_ms(10);
                guard++;
            }
            save_now();                /* one write per jump, not per 40 pages */
            hold = 0;
            continue;
        }

        if (far_from_saved())
            save_now();
    }
}

__attribute__((section(".text.entry")))
void reader_entry(void)
{
    typedef void (*fnp_t)(void);

    /* C runtime initialisation that the injection point never gets: crt0 only
     * zeroes the stock application's own BSS window (0x41AA7C0..0x438C7C0),
     * and our .bss sits above it and outside the loaded image, so every static
     * without an explicit initialiser would otherwise start as SDRAM garbage -
     * including the key-event queue, whose head/tail then desynchronise and
     * deliver phantom presses. */
    bss_clear();
    save_enabled = 1;                   /* .bss is zero now, so state it here */

    hal_init();                         /* register writes only: fast */

    int stock = 0;
    for (int i = 0; i < BOOT_GATE_TENTHS; i++) {
        if (hal_keys() & HK_BACK) {
            stock = 1;
            break;
        }
        hal_delay_ms(10);
    }

    if (!stock) {
        epd_set_orientation(3);         /* panel is mounted rotated 180 degrees */

        uint8_t id[3];
        int id_bad = flash_read_id(id);
        if (id_bad)                     /* no flash bus: read-only reader */
            save_enabled = 0;

        unsigned start = 0;
        int loaded = (save_enabled && progress_load(&start, PAGE_COUNT) == 0);
        if (loaded) {
            cur = (int)start;
            saved_page = cur;
        } else {
            cur = 0;
        }

#ifdef DIAG_OVERLAY
        diag_mode = (unsigned)((flash_seen_sfc_con >> 8) & 0xFu);
        diag_bits = 0;
        if (!id_bad)
            diag_bits |= 1;
        if (flash_last_enter_ok)
            diag_bits |= 2;
        if (loaded)
            diag_bits |= 4;
#endif

        partials = 0;
        show(0);
        reader_loop();
    }

    /* Handing back: either boot the stock bank (tag switch, two-bank layout) or,
 * in the single-bank layout, run this slot's own application as a tail call. */
#ifndef EXIT_TAIL_ONLY
    if (switch_to_stock_bank() == 0)
        hal_reset();
#endif

    ((fnp_t)ORIG_INIT_ADDR)();
}