/* Linker script: place the injected reader high in SDRAM.
 *
 * The stock app keeps boot-sensitive state in the SDRAM just above 0x4390000
 * (roughly 0x43900E6..0x4391F40): a 230-byte stub there hands off fine, but an
 * 8 KB reader overwrites it and the stock boot crash-loops. So the whole reader
 * (code + data + bss) lives at 0x4700000, well clear of that region and of the
 * page-table / font / text buffers at 0x43C0000..0x452xxxx.
 */
ENTRY(reader_entry)

SECTIONS
{
    . = 0x4390000;

    .text : {
        KEEP(*(.text.entry))
        *(.text*)
    }
    .rodata : ALIGN(4) {
        *(.rodata*)
        /* the SDK's filesystems register themselves by placing a descriptor in
         * .vfs_operations; vfs.c walks the list between these two symbols */
        . = ALIGN(4);
        vfs_ops_begin = .;
        KEEP(*(.vfs_operations))
        KEEP(*(.early.initcall))
        vfs_ops_end = .;
    }
    .data   : ALIGN(4) {
        *(.data*) *(.sdata*)
        . = ALIGN(4);
        device_node_begin = .;
        KEEP(*(.device_node))
        device_node_end = .;
    }
    .bss (NOLOAD) : ALIGN(4) {
        __bss_start = .;
        *(.bss*) *(.sbss*) *(COMMON)
        . = ALIGN(4);
        __bss_end = .;
    }
    /DISCARD/ : { *(.comment) *(.note*) }
}