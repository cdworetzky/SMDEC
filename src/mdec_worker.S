.text
.align 2
.global _smdec_movie_worker_entry
_smdec_movie_worker_entry:
    mov #-16,r0
    extu.b r0,r0
    ldc r0,sr
    mov.l .Lstack,r15
    mov.l .Lccr,r1
    mov #17,r0
    mov.b r0,@r1
    mov.l .Lworker,r1
    jmp @r1
    nop
.align 2
.Lccr: .long 0xfffffe92
.Lstack: .long 0x060f0000
.Lworker: .long _smdec_movie_worker

/* r4 = RGB555 page, r5 = 8x8 luma, r6/r7 = Cr/Cb in eighths.
 * One chroma pair selects a row of the movie-only VDP1 lookup table. */
.macro pair y0,y1,ptr
    mov.b @(\y0,r5),r0
    and #254,r0
    mov.w @(r0,r2),r1
    mov.b @(\y1,r5),r0
    and #254,r0
    mov.w @(r0,r2),r0
    extu.w r0,r0
    shll16 r1
    or r1,r0
    mov.l r0,@\ptr
.endm
.align 2
.global _smdec_paint
_smdec_paint:
    mov.l r8,@-r15
    mov.l r9,@-r15
    mov.l r10,@-r15
    mov.l r11,@-r15
    mov.l r12,@-r15
    mov.l .Lcolor,r8
    mov.w .Lcr,r9
    mov.w .Lcb,r10
    mov.w .Lskip,r11
    mov #4,r12
.Lrows:
    mov r4,r3
    add r11,r3
    .rept 4
    mov.l @r6+,r2
    mov.l @r7+,r1
    add #16,r2
    add #32,r1
    and r9,r2
    and r10,r1
    shll8 r2
    shll2 r1
    add r8,r2
    add r1,r2
    pair 2,6,r4
    add #32,r5
    pair 2,6,r3
    add #-24,r5
    add #4,r3
    add #4,r4
    .endr
    add #16,r6
    add #16,r7
    add #32,r5
    mov r3,r4
    add #-16,r4
    dt r12
    bt 1f
    bra .Lrows
    add r11,r4
1:
    mov.l @r15+,r12
    mov.l @r15+,r11
    mov.l @r15+,r10
    mov.l @r15+,r9
    rts
    mov.l @r15+,r8
.align 2
.Lcolor: .long 0x25c00000
.Lcr: .short 0x7e0
.Lcb: .short 0x7c0
.Lskip: .short 16

/* AAN inverse transform. Keep both passes at the same precision. The
 * constants are Q16. Each pass consumes rows and writes columns. */
.macro mulq reg,ofs
    mov.l @(\ofs,r12),r11
    mul.l r11,\reg
    sts macl,\reg
    swap.w \reg,\reg
    exts.w \reg,\reg
.endm
.align 2
.global _smdec_transform
_smdec_transform:
    mov.l r8,@-r15
    mov.l r9,@-r15
    mov.l r10,@-r15
    mov.l r11,@-r15
    mov.l r12,@-r15
    mov.l r13,@-r15
    mov.l r14,@-r15
    mov.l r4,@-r15
    add #-128,r15
    add #-128,r15
    mov r15,r5
    mova .Lcoeff,r0
    mov r0,r12
    mov #2,r14
.Lpass:
    mov #8,r13
.Lidct:
    mov.l @r4+,r0
    mov.l @r4+,r1
    mov.l @r4+,r2
    mov.l @r4+,r3
    mov.l @r4+,r6
    mov.l @r4+,r7
    mov.l @r4+,r8
    mov.l @r4+,r9
    /* Constant vector in a sparse row. */
    mov r1,r11
    or r2,r11
    or r3,r11
    or r6,r11
    or r7,r11
    or r8,r11
    or r9,r11
    tst r11,r11
    bf .Lgeneral
    .rept 3
    mov.l r0,@r5
    mov.l r0,@(32,r5)
    add #64,r5
    .endr
    mov.l r0,@r5
    mov.l r0,@(32,r5)
    bra .Lrowend
    nop
.Lgeneral:
    /* r0,r6 = a+f,a-f. r2,r8 = u,v. */
    mov r0,r10
    add r6,r0
    sub r6,r10
    mov r2,r6
    add r8,r2
    sub r8,r6
    mulq r6,0
    sub r2,r6
    mov r0,r8
    add r2,r0
    sub r2,r8
    mov r10,r2
    add r6,r10
    sub r6,r2
    /* t0,t1,t2,t3 = r0,r10,r2,r8. */
    mov r3,r6
    add r7,r3
    sub r7,r6
    mov r1,r7
    add r9,r1
    sub r9,r7
    mov r7,r9
    sub r6,r9
    mulq r9,4
    mulq r6,8
    mulq r7,12
    mov r1,r11
    add r3,r1
    sub r3,r11
    mov r11,r3
    mulq r3,0
    add r9,r6
    sub r1,r6
    sub r6,r3
    sub r9,r7
    add r3,r7
    /* t7,t6,t5,t4 = r1,r6,r3,r7. */
    mov r0,r11
    add r1,r0
    sub r1,r11
    mov.l r0,@r5
    mov r10,r0
    add r6,r10
    sub r6,r0
    mov.l r10,@(32,r5)
    add #64,r5
    mov r2,r10
    add r3,r2
    sub r3,r10
    mov.l r2,@r5
    mov r8,r2
    sub r7,r8
    add r7,r2
    mov.l r8,@(32,r5)
    add #64,r5
    mov.l r2,@r5
    mov.l r10,@(32,r5)
    add #64,r5
    mov.l r0,@r5
    mov.l r11,@(32,r5)
.Lrowend:
    add #-128,r5
    dt r13
    bf/s .Lidct
    add #-60,r5
    dt r14
    bt .Lret
    mov r15,r4
    mov r15,r5
    add #124,r5
    add #124,r5
    bra .Lpass
    mov.l @(8,r5),r5
.Lret:
    add #124,r15
    add #124,r15
    add #12,r15
    mov.l @r15+,r14
    mov.l @r15+,r13
    mov.l @r15+,r12
    mov.l @r15+,r11
    mov.l @r15+,r10
    mov.l @r15+,r9
    rts
    mov.l @r15+,r8
.align 2
.Lcoeff: .long 92682,121095,171254,70936

/* BS v2 block. Reader keeps 16..32 valid bits left aligned. Extra valid
 * bits are counted in units of four for indexing .Lpowers. */
.macro check_word
    cmp/hs r7,r4
    bf 9f
    bra .Lbad
    nop
9:
.endm
.macro fill
    check_word
    mov.w @r4+,r2
    add #64,r5
    swap.b r2,r2
    mov #64,r0
    sub r5,r0
    mov.l @(r0,r9),r0
    extu.w r2,r2
    mul.l r0,r2
    sts macl,r0
    or r0,r3
.endm
.align 2
.global _smdec_unpack
_smdec_unpack:
    mov.l r8,@-r15
    mov.l r9,@-r15
    mov.l r10,@-r15
    mov.l r11,@-r15
    mov.l r12,@-r15
    mov.l r13,@-r15
    mov.l r14,@-r15
    mov r4,r14
    mov r5,r11
    mov r5,r12
    add #127,r12
    add #125,r12
    mov.l .Lcodes,r8
    mova .Lpowers,r0
    mov r0,r9
    mov.l .Lmask,r10
    mov.l @(4,r14),r3
    mov.l @(8,r14),r5
    mov.l @r14,r4
    mov r3,r1
    shlr16 r1
    exts.w r1,r1
    shar r1
    tst r7,r7
    bt 1f
    shar r1
1:  mov #-16,r0
    and r0,r1
    tst r7,r7
    bf 2f
    mov #-32,r0
    and r0,r1
2:  mov.l r1,@r6
    mov #0,r0
    mov r6,r1
    add #4,r1
    .rept 4
    .irp a,0,4,8,12,16,20,24,28,32,36,40,44,48,52,56
    mov.l r0,@(\a,r1)
    .endr
    add #60,r1
    .endr
    mov.l r0,@r1
    mov.l r0,@(4,r1)
    mov.l r0,@(8,r1)
    mov.l @(12,r14),r7
    shll8 r3
    shll2 r3
    add #-40,r5
    cmp/pz r5
    bt .Lcode
.Lrefill:
    fill
.Lcode:
    mov r3,r0
    shlr16 r0
    shlr2 r0
    shlr2 r0
    shlr r0
    and r10,r0
    mov.l @(r0,r8),r2
    mov r2,r0
    shlr16 r0
    tst r0,r0
    bt .Lspecial
.Lsymbol:
    mov r2,r0
    shlr8 r0
    extu.b r0,r0
    mov.l @(r0,r9),r1
    sub r0,r5
    mul.l r1,r3
    extu.b r2,r0
    add r0,r11
    sts macl,r3
    swap.w r2,r2
.Lstore:
    cmp/hi r12,r11
    bt .Lbad
    mov.l @r11,r0
    muls.w r0,r2
    swap.w r0,r0
    extu.w r0,r0
    sts macl,r1
    mov.l r1,@(r0,r6)
    cmp/pz r5
    bt .Lcode
    bra .Lrefill
    nop
.Lspecial:
    mov r2,r0
    cmp/eq #2,r0
    bt .Leob
    cmp/eq #1,r0
    bt .Lescape
    tst r2,r2
    bt .Lbad
    mov r3,r0
    tst r5,r5
    bf 1f
    check_word
    mov.w @r4,r1
    swap.b r1,r1
    extu.w r1,r1
    or r1,r0
1:  shlr8 r0
    shlr2 r0
    shlr2 r0
    shlr r0
    mov.w .Lext,r1
    and r1,r0
    add r2,r0
    mov.l @(r0,r8),r2
    mov r2,r0
    shlr16 r0
    tst r0,r0
    bt .Lbad
    tst r5,r5
    bf .Lsymbol
    /* Refill before a possible 17-bit code. Consume the first bit now. */
    mov r2,r13
    shll r3
    add #-4,r5
    fill
    mov r13,r2
    mov.w .Lminus,r0
    add r0,r2
    bra .Lsymbol
    nop
.Lescape:
    shll2 r3
    shll2 r3
    shll2 r3
    add #-24,r5
    cmp/pz r5
    bt 1f
    fill
1:  mov r3,r0
    shlr16 r0
    mov r0,r2
    shlr8 r0
    and #252,r0
    add #4,r11
    add r0,r11
    shll2 r2
    shll2 r2
    shll2 r2
    exts.w r2,r2
    .rept 6
    shar r2
    .endr
    shll16 r3
    bra .Lstore
    add #-64,r5
.Lbad:
    bra .Lpop
    mov #-1,r0
.Leob:
    add #-8,r5
    shll2 r3
    cmp/pz r5
    bt 1f
    fill
1:  mov.l r4,@r14
    mov.l r3,@(4,r14)
    mov.l r5,@(8,r14)
    mov r12,r0
    sub r11,r0
    cmp/eq #252,r0
    movt r0
    xor #1,r0
.Lpop:
    mov.l @r15+,r14
    mov.l @r15+,r13
    mov.l @r15+,r12
    mov.l @r15+,r11
    mov.l @r15+,r10
    mov.l @r15+,r9
    rts
    mov.l @r15+,r8
.align 2
.Lmask: .long 2044
.align 2
.Lcodes: .long _smdec_ac_codes
.Lpowers:
    .long 1,2,4,8,16,32,64,128,256,512,1024,2048,4096,8192,16384,32768,65536,131072
.Lext: .short 1020
.Lminus: .short -1024
