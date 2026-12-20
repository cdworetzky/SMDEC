; Movie sound CPU. The SH-2 publishes complete 2700-byte pages via READY.
; The DSP echoes the signed byte offset of the sample it is reading.
; All four lanes move down together, 8192 ticks apart. A3 points at
; the middle of the 64 KiB ring so D1.w wraps without a branch.
READY   equ $100
FIRST   equ $102
RUN     equ $104
DONE    equ $106
FAULT   equ $108
LOW     equ $10a
LIMIT   equ $10c
CLOCK   equ $30e06
PAGES   equ $10000
        org $400
start:  move.w #$2700,sr
        lea $28000,a3
        lea CLOCK,a5
        move.w (a5),d1
        subi.w #2048,d1
        ; Clear both predictor histories before the SH-2 opens the mixer.
        move.w #255,d6
.prime: bsr silence
        dbra d6,.prime
        move.w d1,FIRST.w
        move.w #1,RUN.w
        moveq #0,d7
        move.w #$6000,d4
        lea PAGES,a0
.page:  cmp.w READY.w,d7
        bhs.s .page
        lea 2700(a0),a4
.unit:  bsr space
        ; One table per shift, indexed by the unmodified stereo byte.
        moveq #0,d3
        move.b (a0)+,d3
        move.w d3,d0
        andi.w #15,d0
        lsl.w #8,d0
        add.w d0,d0
        lea $4000,a1
        adda.w d0,a1
        andi.w #$30,d3
        lsl.w #4,d3
        moveq #0,d2
        move.b (a0)+,d2
        move.w d2,d0
        andi.w #15,d0
        lsl.w #8,d0
        add.w d0,d0
        lea $6000,a2
        adda.w d0,a2
        andi.w #$30,d2
        lsl.w #6,d2
        or.w d2,d3
        moveq #27,d6
.pair:  moveq #0,d0
        move.b (a0)+,d0
        add.w d0,d0
        move.w d1,0(a3,d1.w)
        addi.w #$4000,d1
        move.w 0(a1,d0.w),0(a3,d1.w)
        addi.w #$4000,d1
        move.w 0(a2,d0.w),0(a3,d1.w)
        addi.w #$4000,d1
        move.w d3,d2
        or.w d4,d2
        move.w d2,0(a3,d1.w)
        addi.w #$3ffe,d1
        subi.w #$1000,d4
        bne.s .next
        ; A seventh output tick holds both histories. Phase continues
        ; across unit boundaries because 28 is not divisible by six.
        moveq #0,d5
        bsr blank
        move.w #$6000,d4
.next:  dbra d6,.pair
        cmpa.l a4,a0
        blo .unit
        addq.w #1,d7
        move.w d7,DONE.w
        cmp.w LIMIT.w,d7
        beq.s .tail
        cmpa.l #PAGES+16*2700,a0
        blo .page
        lea PAGES,a0
        bra .page
.tail:  bsr space
        moveq #27,d6
.zero:  bsr silence
        dbra d6,.zero
        bra.s .tail

; Keep at most 6400 ticks plus one unit queued. Negative lead means
; the DSP caught up. Stop rather than replaying a stale page.
space:  move.w (a5),d0
        sub.w d1,d0
        bmi.s .late
        cmpi.w #12800,d0
        bhi.s space
        cmp.w LOW.w,d0
        bhs.s .ok
        move.w d0,LOW.w
.ok:    rts
.late:  move.w #1,FAULT.w
.halt:  bra.s .halt

silence:
        move.w #$1000,d5
blank:  move.w d1,0(a3,d1.w)
        addi.w #$4000,d1
        move.w #0,0(a3,d1.w)
        addi.w #$4000,d1
        move.w #0,0(a3,d1.w)
        addi.w #$4000,d1
        move.w d5,0(a3,d1.w)
        addi.w #$3ffe,d1
        rts
