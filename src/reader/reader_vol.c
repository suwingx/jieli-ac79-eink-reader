/*
 * Volume-based text reader.
 *
 * The book is stored LZ4-compressed in three flash slots; the whole thing does not
 * fit SDRAM at once, so one volume is decompressed at a time into the text window.
 * Paging past the end of a volume loads the next one; paging back at the start
 * loads the previous one. Everything else (font, engine, view, menu) is unchanged.
 */
#include <stdint.h>
#include "epd_ssd1680.h"
#include "fb.h"
#include "hal.h"
#include "flash_wr.h"
#include "pages.h"
#include "book_loader.h"
#include "text_view.h"
#include "nav.h"
#include "toc.h"
#include "lz4dec.h"
#include "book/vols.h"

#define FONT_FLASH  0x006F8000u
#define FONT_SIZE   284451u
#define FONT_CRC    0x7394ABB9u
#define BM_ADDR     0x00CD1000u

/* text window: starts just above the font image and must end below the top of the
 * 8 MB SDRAM (0x4800000) for the largest volume */
#define TEXT_WINDOW 0x004450000u

#define READER_BOOT_TENTHS 250      /* 2.5 s window: big+small can be held */
#define HOLD_LIMIT  40
#define OK_HOLD     60
#define VOL_SHIFT   20               /* progress packs volume<<20 | page */

static int cur;                      /* page inside the current volume */
static int vol_cur = -1;
static int partials;
static int saved_key = -1;
static int save_enabled;
static book_handle book;
static text_view view;
static nav_state nav;
static toc_index toc;
static uint8_t frame[FB_BYTES];

extern uint32_t __bss_start[];
extern uint32_t __bss_end[];

static void bss_clear(void)
{
    volatile uint32_t *p;
    for (p = __bss_start; p < __bss_end; ++p)
        *p = 0;
}

#define RV_S2(x) #x
#define RV_S(x) RV_S2(x)
__attribute__((naked, noreturn))
static void stock_jump(void)
{
    __asm__ volatile(
        "r0 = " RV_S(CRT0_SP) "\n\t"
        "sp = r0\n\t"
        "r0 = " RV_S(CRT0_RET_ADDR) "\n\t"
        "rets = r0\n\t"
        "r0 = " RV_S(STOCK_INIT_ADDR) "\n\t"
        "goto r0\n\t");
}

/* Leaving the reader: drop the panel back to its power-on state and reboot, so
 * the next boot runs the stock default instead of coming back here. */
static void goto_stock(void)
{
    epd_hard_reset();
    hal_reset();
    for (;;) {
    }
}

static int spi_read(void *ctx, uint32_t addr, void *dst, uint32_t len)
{
    (void)ctx;
    return flash_read(addr, dst, len) ? -1 : 0;
}

static int lz4_read(uint32_t addr, void *dst, uint32_t len)
{
    return flash_read(addr, dst, len) ? -1 : 0;
}

static void show(int partial)
{
    if (tv_render(&view, (uint32_t)cur, frame) != TV_OK)
        return;
    if (partial)
        epd_partial(frame);
    else
        epd_full(frame);
}

static int key_now(void)
{
    return (vol_cur << VOL_SHIFT) | cur;
}

static void save_now(void)
{
    if (!save_enabled)
        return;
    int k = key_now();
    if (progress_save((unsigned)k) == 0)
        saved_key = k;
    else
        save_enabled = 0;
}

static int far_from_saved(void)
{
    if (saved_key < 0)
        return 1;
    int d = key_now() - saved_key;
    return d >= SAVE_STEP || -d >= SAVE_STEP;
}

/* Decompress volume v into the text window and re-paginate. */
static int load_vol(int v)
{
    if (v == vol_cur)
        return 0;
    if (v < 0 || v >= VOL_COUNT)
        return -1;

    int n = lz4_flash_decompress(lz4_read, vols[v].addr, vols[v].comp,
                                 (uint8_t *)TEXT_WINDOW, vols[v].raw);
    if (n != (int)vols[v].raw)
        return -1;

    book.text = (const uint8_t *)TEXT_WINDOW;
    book.text_len = vols[v].raw;
    if (tv_open(&view, &book) != TV_OK)
        return -1;
    toc_build(&toc, book.text, book.text_len);
    vol_cur = v;
    return 0;
}

/* Chapter list: the only practical way to move through ~9500 pages. */
static void open_toc(void)
{
    int cursor = 0;
    int top = 0;

    if (toc.count <= 0)
        return;
    cursor = toc_find(&toc, view.pages[cur]);
    if (cursor < 0)
        cursor = 0;
    top = cursor - 4;
    if (top < 0)
        top = 0;

    int first = 1;
    for (;;) {
        toc_render(&toc, &book.font, cursor, top, frame, FB_STRIDE);
        if (first) {
            epd_full(frame);
            first = 0;
        } else {
            epd_partial(frame);
        }

        unsigned ev = 0;
        while (!(ev = hal_key_event()))
            hal_delay_ms(10);

        if (ev & HK_OK) {
            int t = 0;
            while ((hal_keys() & HK_OK) && t < OK_HOLD) {
                hal_delay_ms(10);
                t++;
            }
            if (t >= OK_HOLD) {
                /* long OK in the list = bookmark the page we were reading */
                nav_init(&nav, &book.font, view.page_count, (uint32_t)cur);
                nav_bm_load(&nav, BM_ADDR);
                int slot = -1;
                for (int i = 0; i < NAV_MAX_BM; i++)
                    if (nav.bm[i] == NAV_BM_EMPTY) { slot = i; break; }
                if (slot < 0)
                    slot = 0;
                nav.bm[slot] = (uint32_t)cur;
                nav_bm_save(&nav, BM_ADDR);
                continue;
            }
        }

        int act = toc_key(&toc, &cursor, &top, ev, hal_keys());
        if (act < 0)
            break;
        if (act > 0) {
            uint32_t page = tv_page_of_offset(&view, toc.off[cursor]);
            if (page != TV_PAGE_INVALID) {
                cur = (int)page;
                saved_key = -1;
                save_now();
            }
            break;
        }
    }
    partials = 0;
    show(0);
}

static void go(int next)
{
    if (next < 0) {
        if (vol_cur > 0 && load_vol(vol_cur - 1) == 0) {
            cur = (int)view.page_count - 1;
            saved_key = -1;
            partials = 0;
            show(0);
        }
        return;
    }
    if (next >= (int)view.page_count) {
        if (vol_cur + 1 < VOL_COUNT && load_vol(vol_cur + 1) == 0) {
            cur = 0;
            saved_key = -1;
            partials = 0;
            show(0);
        }
        return;
    }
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

static void open_nav(void)
{
    nav_init(&nav, &book.font, view.page_count, (uint32_t)cur);
    nav_bm_load(&nav, BM_ADDR);

    int first = 1;
    for (;;) {
        nav_render(&nav, frame, FB_STRIDE);
        if (first) {
            epd_full(frame);
            first = 0;
        } else {
            epd_partial(frame);
        }

        unsigned ev = 0;
        while (!(ev = hal_key_event()))
            hal_delay_ms(10);

        int act = nav_key(&nav, ev, hal_keys());
        if (act == NAV_ACT_EXIT)
            break;
        if (act == NAV_ACT_JUMP) {
            cur = (int)nav.target_page;
            saved_key = -1;
            partials = 0;
            show(0);
            save_now();
            break;
        }
        if (act == NAV_ACT_SAVE) {
            int slot = -1;
            for (int i = 0; i < NAV_MAX_BM; i++)
                if (nav.bm[i] == NAV_BM_EMPTY) { slot = i; break; }
            if (slot < 0)
                slot = 0;
            nav.bm[slot] = (uint32_t)cur;
            nav_bm_save(&nav, BM_ADDR);
        }
    }
    partials = 0;
    show(0);
}

static void reader_loop(void)
{
    int hold = 0;

    for (;;) {
        unsigned keys = hal_keys();
        unsigned ev = hal_key_event();

        if (ev & HK_BACK) {
            /* plain exit: the bookmark menu used to live on a small-round hold,
             * but that swallowed the big+small hardware combo needed to reach the
             * stock app. Bookmarks moved into the chapter list instead. */
            save_now();
            return;
        }
        if (ev & HK_OK) {
            int t = 0;
            while ((hal_keys() & HK_OK) && t < OK_HOLD) {
                hal_delay_ms(10);
                t++;
            }
            if (t >= OK_HOLD)
                open_toc();
            else {
                partials = 0;
                show(0);
            }
            hold = 0;
            continue;
        }
        if (ev & HK_POWER) {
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

        go(cur + dir);
        hold++;
        hal_delay_ms(10);

        if (hold > HOLD_LIMIT) {
            unsigned guard = 0;
            while ((hal_keys() & (HK_RIGHT | HK_DOWN | HK_LEFT | HK_UP)) && guard < 400) {
                go(cur + dir * JUMP_PAGES);
                hal_delay_ms(10);
                guard++;
            }
            save_now();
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
    bss_clear();
    save_enabled = 1;
    hal_init();

    /* Boot policy: the stock app is the default. The reader is entered only by
     * holding the small round key while powering on, so a normal power-on after
     * the stock app powered itself down lands back in the stock app instead of
     * in the middle of the novel.
     *
     * This path also sidesteps the old handoff bug: nothing here touches the
     * panel, and a cold boot that hands straight to the stock init is the one
     * combination that was proven to work. */
    {
        /* The reader is entered ONLY by holding the big and the small round key
         * together, which is how the stock app is left: the big round key is the
         * power key, so pressing both makes the PMU reset the chip and both keys
         * are still down when this code runs. Everything else - a normal
         * power-on, a wake from standby, a plain small-round press - goes to the
         * stock app. */
        int combo = 0;
        for (int i = 0; i < READER_BOOT_TENTHS; i++) {
            unsigned k = hal_keys();
            if ((k & HK_BACK) && (k & HK_OK))
                combo++;
            if (combo >= 3)          /* ~300 ms of deliberately holding both */
                break;
            hal_delay_ms(10);
        }
        if (combo < 3) {
            stock_jump();           /* no panel traffic: the clean path */
        }

        /* The combo that got us here is still held and already queued as key
         * events; without draining it the reader's own loop would read a
         * "small round pressed" and exit straight back to the stock app. Wait
         * for the fingers to come off, then drop whatever was queued. */
        int guard = 0;
        while ((hal_keys() & (HK_OK | HK_BACK)) && guard < 500) {
            hal_delay_ms(10);
            guard++;
        }
        while (hal_key_event())
            ;
    }

    epd_set_orientation(3);

    /* font once; the text arrives by decompression, not by a raw flash copy */
    if (book_load_font(spi_read, 0, FONT_FLASH, FONT_SIZE, BL_FONT_BASE,
                       FONT_CRC, &book.font) != BL_OK)
        goto_stock();
    book.text = 0;
    book.text_len = 0;

    int start_vol = 0, start_page = 0;
    unsigned saved = 0;
    if (progress_load(&saved, 0xFFFFFF) == 0) {
        start_vol = (int)(saved >> VOL_SHIFT);
        start_page = (int)(saved & ((1u << VOL_SHIFT) - 1));
        if (start_vol >= VOL_COUNT) {
            start_vol = 0;
            start_page = 0;
        }
    }

    if (load_vol(start_vol) != 0)
        goto_stock();

    uint8_t id[3];
    if (flash_read_id(id))
        save_enabled = 0;

    cur = start_page;
    if (cur >= (int)view.page_count)
        cur = 0;
    saved_key = key_now();

    partials = 0;
    show(0);
    reader_loop();

    goto_stock();
}