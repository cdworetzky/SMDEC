OUTPUT_FORMAT(coff-sh)
ENTRY(_start)
SECTIONS {
    BOOT 0x06004000 : { KEEP(*(BOOT)) }
    .text ALIGN(32) : { *(.text .text.*) *(.strings) }
    .rodata ALIGN(32) : { *(.rodata .rodata.*) }
    .data ALIGN(32) : { *(.data .data.*) }
    .bss ALIGN(32) (NOLOAD) : {
        _zero_begin = .;
        *(.bss .bss.* COMMON)
        . = ALIGN(4);
        _zero_end = .;
        _end = .;
    }
    ASSERT(_end < 0x060e0000, "High work RAM exhausted")
}
