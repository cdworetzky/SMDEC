.section BOOT,"ax"
    .align 2
    .global _start
_start:
    mov # -16,r0
    extu.b r0,r0
    ldc r0,sr
    mov.l stack,r15
    mov.l work,r0
    ldc r0,gbr
    mov.l cache,r1
    mov #17,r0
    mov.b r0,@r1
    mov.l entry,r1
    jmp @r1
    nop
    .align 2
stack: .long 0x060f8000
work:  .long 0x060ffc00
cache: .long 0xfffffe92
entry: .long _boot
