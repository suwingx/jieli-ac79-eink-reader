/*
 * SPI-NOR access for the injected reader.
 *
 * The stock firmware writes flash through the SDK driver (vm_sfc.c), which needs
 * struct device and the VM subsystem. Neither exists at the crt0 injection point,
 * so this module drives the same registers directly.
 */
#ifndef FLASH_WR_H
#define FLASH_WR_H

#include <stdint.h>

/* 16-byte record, written page-aligned inside one erase sector */
#define PROGRESS_MAGIC 0x50454341u        /* "ACEP" */

/* One transaction: the SFC is parked, the command runs, the SFC is restored. */
int flash_read(uint32_t addr, void *buf, int len);

/* Raw primitives; each takes SFC ownership for the duration of the call. */
int flash_erase_4k(uint32_t addr);
int flash_prog(uint32_t addr, const void *buf, int len);   /* <= 256 B, page aligned */

/* Read the JEDEC id (0x9F). 0 on success, 1 if the bus did not answer. */
int flash_read_id(uint8_t id[3]);
int flash_reset(void);

/* Diagnostic taps: the register values seen when the flash was last taken over,
 * and whether that takeover succeeded. Used by the on-screen overlay build. */
extern uint32_t flash_seen_sfc_con;
extern uint32_t flash_seen_spi_con;
extern int flash_last_enter_ok;

/* Page-position record kept at PROGRESS_ADDR. 0 = ok, negative = no valid record. */
int progress_load(unsigned *page, unsigned count);
int progress_save(unsigned page);

/*
 * Make the stock bank boot instead of the reader bank: raise bank1's tag above
 * bank2's in its directory head, then the caller resets the chip. The whole 4 KB
 * sector is rewritten, because the head sits in the same sector as the table.
 */
int switch_to_stock_bank(void);

#endif