/*
 * SPI-NOR access for the injected reader - direct register programming.
 *
 * Reconstructed from the SDK's own driver (cpu.a -> vm_sfc.c), which is shipped
 * as LLVM bitcode, so the sequence below is the vendor's, not a guess:
 *
 *   0x40200  SFC con     bit31 = busy.  Zeroed while we own the bus, restored after.
 *   0x11C00  SPI0 con    bit3 start, bit12 read direction, bit15 done, bit14 ack
 *   0x11C08  SPI0 data   commands, addresses and payload all pass through here
 *   0x500C0  port D out  bit0 = flash /CS (1 = deselected)
 *   0x500C8  port D dir  bit0 = 0 -> output
 *   0x5101C  pad control bit5 low while SPI0 owns the flash pins
 *
 * This code runs from SDRAM (0x4380000), so parking the flash controller does
 * not cut the instruction stream, and the page frames live in SDRAM as well.
 */
#include <stdint.h>
#include <string.h>
#include "flash_wr.h"
#include "pages.h"

#define SFC_CON (*(volatile uint32_t *)0x40200u)
#define SPI_CON (*(volatile uint32_t *)0x11C00u)
#define SPI_BUF (*(volatile uint32_t *)0x11C08u)
#define PD_OUT  (*(volatile uint32_t *)0x500C0u)
#define PD_DIR  (*(volatile uint32_t *)0x500C8u)
#define SFC_PAD (*(volatile uint32_t *)0x5101Cu)

#define SPI_START 0x0008u
#define SPI_READ  0x1000u
#define SPI_DONE  0x8000u
#define SPI_ACK   0x4000u
#define SFC_BUSY  0x80000000u

#define SPI_CON_BYTE_MODE 0x1029u     /* what the SDK's flash_info falls back to */

static uint32_t saved_sfc_con;
static uint32_t saved_spi_con;

/* diagnostic taps, see flash_wr.h */
uint32_t flash_seen_sfc_con;
uint32_t flash_seen_spi_con;
int flash_last_enter_ok;

static void bus_delay(void)
{
    for (volatile int i = 0; i < 12; i++) {}
}

static void cs(int level)
{
    PD_DIR &= ~1u;
    if (level)
        PD_OUT |= 1u;
    else
        PD_OUT &= ~1u;
    bus_delay();
}

/* Bounded: the vendor driver spins here forever, which at the crt0 injection
 * point would leave the device frozen before it ever draws anything. */
static int wait_sfc_idle(void)
{
    for (uint32_t n = 1000000; n; n--)
        if (!(SFC_CON & SFC_BUSY))
            return 0;
    return -1;
}

static int enter_spi(void)
{
    saved_spi_con = SPI_CON;
    saved_sfc_con = SFC_CON;

    flash_seen_spi_con = saved_spi_con;     /* what the bootloader left behind */
    flash_seen_sfc_con = saved_sfc_con;

    if (wait_sfc_idle()) {
        flash_last_enter_ok = 0;
        return -1;               /* nothing touched yet: safe to bail out */
    }
    flash_last_enter_ok = 1;

    SFC_CON = 0;                 /* stop the controller: the pins are ours now */
    SFC_PAD &= ~0x20u;
    SPI_CON = 0;
    SPI_CON = SPI_CON_BYTE_MODE;
    return 0;
}

static void exit_spi(void)
{
    SPI_CON = saved_spi_con;
    SFC_PAD |= 0x20u;

    wait_sfc_idle();
    SFC_CON = saved_sfc_con;     /* restore even on timeout, or the app cannot fetch */
}

static int spi_wait(void)
{
    for (uint32_t n = 200000; n; n--) {
        if (SPI_CON & SPI_DONE) {
            SPI_CON |= SPI_ACK;
            return 0;
        }
    }
    SPI_CON |= SPI_ACK;
    return -1;
}

static int spi_put(uint8_t b)
{
    SPI_CON |= SPI_START;
    SPI_CON &= ~SPI_READ;
    SPI_BUF = b;
    int r = spi_wait();
    SPI_CON &= ~SPI_START;
    return r;
}

static int spi_get(uint8_t *out)
{
    SPI_CON |= SPI_START | SPI_READ;
    SPI_BUF = 0xFFu;
    int r = spi_wait();
    *out = (uint8_t)SPI_BUF;
    SPI_CON &= ~SPI_START;
    return r;
}

/*
 * Some boot configurations leave the flash in a continuous-read mode (the SFC's
 * con bits 8..11 are 6 or 7, meaning the mapped reads use 0xBB / 0xEB with the
 * mode byte 0xA0). Such a flash ignores commands until it is clocked with a
 * dummy byte (one for 0xBB, two for 0xEB), and the mapped reads the rest of the
 * firmware does afterwards stay valid only because it is put back into that
 * mode before we return. Breaking it without re-arming turns every later font
 * and resource read into garbage, so both halves are done here.
 */
static int leave_continue_mode(void)
{
    unsigned mode = (saved_sfc_con >> 8) & 0xFu;

    if (mode == 7) {
        cs(0);
        spi_put(0xFF);
        cs(1);
        return 1;
    }
    if (mode == 6) {
        cs(0);
        spi_put(0xFF);
        spi_put(0xFF);
        cs(1);
        return 1;
    }
    return 0;
}

/* Wide transfers: the vendor driver's DMA path writes/reads the data register
 * without the byte-mode start bit, and switches the data-line count in con. */
static int spi_put_wide(uint8_t b)
{
    SPI_BUF = b;
    return spi_wait();
}

static int spi_get_wide(uint8_t *out)
{
    SPI_BUF = 0xFFu;
    int r = spi_wait();
    *out = (uint8_t)SPI_BUF;
    return r;
}

/* The vendor's enter_continue_mode(): a one-byte read at offset 0 issued with
 * the continuous-mode byte, which leaves the part streaming again. */
static void enter_continue_mode(void)
{
    unsigned mode = (saved_sfc_con >> 8) & 0xFu;
    uint8_t dummy;

    if (mode != 6 && mode != 7)
        return;

    cs(0);
    spi_put(mode == 7 ? 0xEB : 0xBB);          /* opcode on one line */

    if (mode == 7)
        SPI_CON = (SPI_CON & ~0x0609u) | 0x0900u;   /* four data lines */
    else
        SPI_CON = (SPI_CON & ~0x0B09u) | 0x0400u;   /* two data lines */

    spi_put_wide(0x00);                        /* address 0, big endian */
    spi_put_wide(0x00);
    spi_put_wide(0x00);
    spi_put_wide(0xA0);                        /* mode byte: keep streaming */

    if (mode == 7) {
        spi_get_wide(&dummy);
        spi_get_wide(&dummy);                  /* 0xEB needs two dummy bytes */
    }
    spi_get_wide(&dummy);                      /* the byte the driver reads */

    SPI_CON = SPI_CON_BYTE_MODE;
    cs(1);
}

static void write_enable(void)
{
    cs(0);
    spi_put(0x06);
    cs(1);
}

static int wait_ready(void)
{
    /* a 4 KB sector erase on this part is ~45 ms; the loop is far longer */
    for (uint32_t n = 120000; n; n--) {
        uint8_t sr = 0;
        cs(0);
        spi_put(0x05);
        spi_get(&sr);
        cs(1);
        if (!(sr & 1u))
            return 0;
    }
    return -1;
}

static uint8_t read_sr1(void)
{
    uint8_t sr = 0;
    cs(0);
    spi_put(0x05);
    spi_get(&sr);
    cs(1);
    return sr;
}

/* Clear the block-protect bits. GD25Q128 ignores the status-register write
 * unless the write-enable-for-status sequence (0x50) is issued first, which is
 * exactly the case when the bootloader left SRP0 set. */
static void clear_block_protect(void)
{
    cs(0);
    spi_put(0x50);          /* EWSR */
    cs(1);
    write_enable();
    cs(0);
    spi_put(0x01);          /* write status register 1 */
    spi_put(0x00);
    cs(1);
    wait_ready();

    if (read_sr1() & 0x7Cu) {           /* still protected: plain WREN path */
        write_enable();
        cs(0);
        spi_put(0x01);
        spi_put(0x00);
        cs(1);
        wait_ready();
    }
}

static void send_addr(uint32_t addr)
{
    spi_put((uint8_t)(addr >> 16));
    spi_put((uint8_t)(addr >> 8));
    spi_put((uint8_t)addr);
}

static int raw_read(uint32_t addr, uint8_t *buf, int len)
{
    cs(0);
    spi_put(0x03);
    send_addr(addr);
    for (int i = 0; i < len; i++)
        spi_get(&buf[i]);
    cs(1);
    return 0;
}

static int raw_prog(uint32_t addr, const uint8_t *buf, int len)
{
    if (wait_ready())
        return -2;
    write_enable();
    cs(0);
    spi_put(0x02);
    send_addr(addr);
    for (int i = 0; i < len; i++)
        spi_put(buf[i]);
    cs(1);
    return wait_ready();
}

static int raw_erase_4k(uint32_t addr)
{
    if (wait_ready())
        return -2;
    write_enable();
    cs(0);
    spi_put(0x20);
    send_addr(addr);
    cs(1);
    return wait_ready();
}

int flash_read(uint32_t addr, void *buf, int len)
{
    if (enter_spi())
        return -1;
    int cont = leave_continue_mode();
    int r = raw_read(addr, (uint8_t *)buf, len);
    if (cont)
        enter_continue_mode();
    exit_spi();
    return r;
}

int flash_erase_4k(uint32_t addr)
{
    if (enter_spi())
        return -1;
    int cont = leave_continue_mode();
    int r = raw_erase_4k(addr);
    if (cont)
        enter_continue_mode();
    exit_spi();
    return r;
}

int flash_prog(uint32_t addr, const void *buf, int len)
{
    if (enter_spi())
        return -1;
    int cont = leave_continue_mode();
    int r = raw_prog(addr, (const uint8_t *)buf, len);
    if (cont)
        enter_continue_mode();
    exit_spi();
    return r;
}

int flash_read_id(uint8_t id[3])
{
    if (enter_spi())
        return 1;
    int cont = leave_continue_mode();
    cs(0);
    spi_put(0x9F);
    for (int i = 0; i < 3; i++)
        spi_get(&id[i]);
    cs(1);
    if (cont)
        enter_continue_mode();
    exit_spi();

    /* an unconnected bus reads all 0x00 or all 0xFF */
    return (id[0] == 0x00 && id[1] == 0x00 && id[2] == 0x00) ||
           (id[0] == 0xFF && id[1] == 0xFF && id[2] == 0xFF);
}

/* Software-reset the flash chip (0x66 enable + 0x99 reset) and restore the SFC.
 * Used before handing back to the stock app: after a long burst of bit-bang reads
 * the chip / controller can be left in a state the stock boot does not expect,
 * which lands it in the interactive standby logo instead of the running app. */
int flash_reset(void)
{
    if (enter_spi())
        return -1;
    leave_continue_mode();
    cs(0); spi_put(0x66); cs(1);
    cs(0); spi_put(0x99); cs(1);
    for (volatile uint32_t n = 48000; n; n--) {}   /* ~2 ms: reset recovery */
    exit_spi();
    return 0;
}

/* ---- the saved page number -------------------------------------------------
 *
 * Four sectors used as a ring: a save always lands in the next sector, never on
 * top of the record that is currently live, so an interrupted write can only
 * lose the newest position, never the one before it. It also spreads erases
 * over four cells.
 */
struct progress {
    uint32_t magic;
    uint32_t seq;
    uint32_t page;
    uint32_t inv;          /* ~page: catches a half-written record */
    uint16_t crc;          /* over the first 16 bytes */
    uint16_t pad;
};

static unsigned cur_slot;      /* sector holding the newest valid record */
static unsigned cur_seq;

static uint16_t crc16(const uint8_t *p, int n)
{
    uint16_t crc = 0;
    while (n--) {
        crc ^= (uint16_t)(*p++) << 8;
        for (int i = 0; i < 8; i++)
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u) : (uint16_t)(crc << 1);
    }
    return crc;
}

static int record_valid(const uint8_t *raw, unsigned count, unsigned *page, unsigned *seq)
{
    const struct progress *r = (const struct progress *)raw;

    if (r->magic != PROGRESS_MAGIC)
        return 0;
    if (r->inv != ~r->page)
        return 0;
    if (r->crc != crc16(raw, 16))
        return 0;
    if (r->page >= count)
        return 0;

    *page = r->page;
    *seq = r->seq;
    return 1;
}

int progress_load(unsigned *page, unsigned count)
{
    uint8_t raw[sizeof(struct progress)];
    unsigned best_set = 0, best_page = 0, best_seq = 0, best_slot = 0;

    cur_slot = PROGRESS_SLOTS - 1;
    cur_seq = 0;

    for (unsigned slot = 0; slot < PROGRESS_SLOTS; slot++) {
        if (flash_read(PROGRESS_ADDR + slot * 0x1000u, raw, (int)sizeof(raw)))
            return -2;

        unsigned pg, sq;
        if (!record_valid(raw, count, &pg, &sq))
            continue;
        if (!best_set || sq > best_seq) {
            best_set = 1;
            best_page = pg;
            best_seq = sq;
            best_slot = slot;
        }
    }

    if (!best_set)
        return -1;

    cur_slot = best_slot;
    cur_seq = best_seq;
    *page = best_page;
    return 0;
}

int progress_save(unsigned page)
{
    uint8_t raw[sizeof(struct progress)];
    struct progress *w = (struct progress *)raw;
    uint8_t back[sizeof(struct progress)];
    unsigned slot = (cur_slot + 1) % PROGRESS_SLOTS;
    uint32_t addr = PROGRESS_ADDR + slot * 0x1000u;

    w->magic = PROGRESS_MAGIC;
    w->seq = cur_seq + 1;
    w->page = page;
    w->inv = ~page;
    w->crc = crc16(raw, 16);
    w->pad = 0xFFFFu;

    for (int attempt = 0; attempt < 2; attempt++) {
        if (flash_erase_4k(addr))
            return -3;
        if (flash_prog(addr, raw, (int)sizeof(raw)))
            return -4;

        if (flash_read(addr, back, (int)sizeof(back)))
            return -5;

        int same = 1;
        for (unsigned i = 0; i < sizeof(back); i++)
            if (back[i] != raw[i]) {
                same = 0;
                break;
            }
        if (same) {
            cur_slot = slot;
            cur_seq = w->seq;
            return 0;
        }

        /* a protected part erases to 0x00 or leaves the old bytes; unlock once */
        if (attempt == 0)
            clear_block_protect();
    }
    return -6;
}

/* ---- handing the device back to the stock bank ----------------------------
 *
 * The bootloader runs whichever bank carries the larger tag in its directory
 * head, so exiting the reader means raising bank1's tag above bank2's and
 * resetting. The head lives in the same 4 KB sector as the file table, so the
 * whole sector is read, patched and written back.
 */
#define STOCK_DIR      0x6000u
#define STOCK_TAG      0x0041u          /* must exceed the reader bank's tag */

static uint8_t sec[0x1000];

static void enc32(uint8_t *b, int n)     /* head is stored xor'd with this LFSR */
{
    uint16_t key = 0xFFFF;
    for (int i = 0; i < n; i++) {
        b[i] ^= (uint8_t)(key & 0xFF);
        key = (uint16_t)((key << 1) ^ ((key & 0x8000) ? 0x1021 : 0));
    }
}

int switch_to_stock_bank(void)
{
    uint8_t head[32];
    uint8_t back[32];
    int sane = 0;

    /* Sanity-check with a 32 byte read first: the full 4 KB sector read is 4096
     * transfers, and one stalled byte would otherwise burn a whole attempt. */
    for (int i = 0; i < 3 && !sane; i++) {
        if (flash_read(STOCK_DIR, head, 32))
            continue;
        enc32(head, 32);
        if (head[16] == 'a' && head[17] == 'p' && head[18] == 'p')
            sane = 1;
    }
    if (!sane)
        return -2;

    head[6] = (uint8_t)(STOCK_TAG & 0xFF);
    head[7] = (uint8_t)(STOCK_TAG >> 8);
    uint16_t c = crc16(head + 2, 30);
    head[0] = (uint8_t)(c & 0xFF);
    head[1] = (uint8_t)(c >> 8);
    enc32(head, 32);                    /* head is now the stored form */

    for (int attempt = 0; attempt < 2; attempt++) {
        if (flash_read(STOCK_DIR, sec, (int)sizeof(sec)))
            return -1;

        memcpy(sec, head, 32);

        /* a blocked erase looks exactly like a successful one, so unlock first
         * and check the write back afterwards */
        clear_block_protect();

        if (flash_erase_4k(STOCK_DIR))
            continue;

        int bad = 0;
        for (unsigned off = 0; off < sizeof(sec); off += 256)
            if (flash_prog(STOCK_DIR + off, sec + off, 256)) {
                bad = 1;
                break;
            }
        if (bad)
            continue;

        if (flash_read(STOCK_DIR, back, 32))
            continue;
        if (memcmp(back, head, 32) == 0)
            return 0;                   /* only report success when it verifies */
    }
    return -5;
}