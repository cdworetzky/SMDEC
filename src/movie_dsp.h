#ifndef SMDEC_MOVIE_DSP_H
#define SMDEC_MOVIE_DSP_H
#include <stdint.h>

/* Word offsets from RBP. Four rotating lanes and fixed TABLE addresses. */
enum { LEFT, RIGHT, CONTROL, CLOCK_IN, AL, BL, AR, BR, MASK, PHASE, ONE, PCM, HISTORY, CLOCK_OUT };
static const uint16_t madrs[] = {
    0x2000, 0x4000, 0x6000, 0, 0x8100, 0x8200, 0x8300, 0x8400,
    0x8500, 0x8600, 0x8700, 0x8701, 0x8702, 0x8703
};
static const int16_t coef[] = {0, -4096, 2048, 1024}; /* effective Q12 */
enum { KEY, D, CA, CB, STAMP, HOLD, INDEX, ROUNDING, CURRENT, LAST, OLDER, RLAST, ROLDER, W0 };
enum { ZERO=2, ADD=1, SUB=5, YRL=8, DOUBLE=16, ADDRESS=0x80 };
enum { UNITY_NEG=1, HALF=2, QUARTER=3, YREG=4 };
enum { TABLE=0x8000, WRITE=0x4000, READ=0x2000, EFFECT=0x1000 };

/* Each row is an SCSP instruction. Keep RAM requests on odd steps,
 * latch reads two steps later and consume the result on a later step. */
#define INPUT(m) (0x8000 | (m)<<6)
#define LATCH(m) (0x20 | (m))
#define MAC(m,y) (INPUT(m) | ((y)==YREG ? 2 : 1)<<13)
#define C(y) ((y)<<9)
#define MEM(index) (0x8100 | (index)<<2) /* NOFL in hardware and legacy DSP cores */
#define LOOKUP(index) (MEM(index) | 2) /* add ADRS_REG */
/* A second ADRL selects a pair of Q12 weights at offsets 112..125
 * in each of five existing parameter tables. NXADR selects the odd one.
 * TEMP descends once per output tick. Store each channel 64 words apart. */
#define TAP(i) (LOOKUP(AL+((i)/2)) | ((i)&1))
#define FILTER(side,i) {(((side)*64+(i))<<8), (2<<13)|((W0+(i)+1)<<6), \
                        ((i)==0 ? ZERO : ADD)|((i)<9 ? YRL : 0),0}
#define CHANNEL(side,last,older,a,b) { \
    [1]  = {0,0,READ,MEM(CONTROL)}, \
    [3]  = {0,LATCH(KEY),READ,MEM(side)}, \
    [4]  = {0,INPUT(KEY),ADDRESS,0}, \
    [5]  = {0,LATCH(D),TABLE|READ,LOOKUP(a)}, \
    [7]  = {0,LATCH(CA),TABLE|READ,LOOKUP(b)}, \
    [9]  = {0,LATCH(CB),TABLE|READ,LOOKUP(MASK)}, \
    [11] = {0,LATCH(HOLD),TABLE|READ,LOOKUP(PHASE)}, \
    [13] = {0,LATCH(INDEX),TABLE|READ,MEM(ONE)}, \
    [15] = {0,LATCH(ROUNDING),READ,MEM(CLOCK_IN)}, \
    [16] = {0,INPUT(INDEX),ADDRESS,0}, \
    [17] = {0,LATCH(STAMP),0,0}, \
    [18] = {0,MAC(STAMP,HALF),ZERO,C(HALF)}, \
    [19] = {0,0,TABLE|WRITE|DOUBLE,MEM(CLOCK_OUT)}, \
    /* Half scale allows coefficients above one. Double, saturate and \
     * quantize through a 16-bit RAM word before feeding history back. */ \
    [20] = {0,INPUT(CA),YRL,0}, \
    [21] = {0,MAC(last,YREG),ZERO|TABLE|READ,TAP(0)}, \
    [22] = {0,MAC(CB,0),YRL|ADD,0}, \
    [23] = {0,MAC(older,YREG)|LATCH(W0),ADD|TABLE|READ,TAP(1)}, \
    [24] = {0,MAC(D,HALF),ADD,C(HALF)}, \
    [25] = {0,MAC(ROUNDING,QUARTER)|LATCH(W0+1),ADD|TABLE|READ,C(QUARTER)|TAP(2)}, \
    [26] = {0,MAC(0,0),ADD,0}, \
    [27] = {0,LATCH(W0+2),TABLE|WRITE|DOUBLE,MEM(PCM)}, \
    [29] = {0,0,TABLE|READ,MEM(PCM)}, \
    /* older' = last + mask*(last - older), mask = -1 on a hold. */ \
    [31] = {0,INPUT(HOLD)|LATCH(CURRENT),YRL|TABLE|READ,TAP(3)}, \
    [32] = {0,MAC(last,YREG),ZERO,0}, \
    [33] = {0,MAC(older,YREG)|LATCH(W0+3),SUB|TABLE|READ,TAP(4)}, \
    [34] = {0,MAC(last,UNITY_NEG),ADD,C(UNITY_NEG)}, \
    [35] = {0,MAC(0,0)|LATCH(W0+4),SUB|TABLE|READ,TAP(5)}, \
    [36] = {0,MAC(0,0),ADD,0}, \
    [37] = {0,LATCH(W0+5),TABLE|WRITE,MEM(HISTORY)}, \
    /* Half-scale TEMP history protects the FIR sum on 24-bit cores. */ \
    [38] = {0,MAC(CURRENT,HALF),ZERO,C(HALF)}, \
    [39] = {0x80|((side)*64),0,TABLE|READ,MEM(HISTORY)}, \
    [41] = {0,LATCH(older),TABLE|READ,MEM(PCM)}, \
    [43] = {0,LATCH(last),TABLE|READ,TAP(6)}, \
    [45] = {0,LATCH(W0+6),TABLE|READ,TAP(7)}, \
    [47] = {0,LATCH(W0+7),TABLE|READ,TAP(8)}, \
    [49] = {0,LATCH(W0+8),TABLE|READ,TAP(9)}, \
    [51] = {0,INPUT(W0)|LATCH(W0+9),YRL,0}, \
    [52] = FILTER(side,0), FILTER(side,1), FILTER(side,2), FILTER(side,3), \
           FILTER(side,4), FILTER(side,5), FILTER(side,6), FILTER(side,7), \
           FILTER(side,8), FILTER(side,9), \
    [62] = {0,0,DOUBLE|EFFECT|((side)<<8),0} \
}
enum { CHANNEL_STEPS=64 };
static const uint16_t mpro[2][CHANNEL_STEPS][4] = {
    CHANNEL(LEFT,LAST,OLDER,AL,BL), CHANNEL(RIGHT,RLAST,ROLDER,AR,BR)
};
_Static_assert(sizeof mpro <= 128*8, "MPRO overflow");

/* Seven fractional positions, newest source sample first. Lanczos-4,
 * normalized to Q12 gain 3648/4096 (about -1 dB to allow overshoot).
 * The kernel is delayed four output ticks to keep all taps causal.
 * Each row is verified independently from the sinc formula in Python. */
static const int16_t fir[7][8] = {
    {-53, 230,-635,2586,1911,-550,196,-37},
    {-37, 196,-550,1911,2586,-635,230,-53},
    {-19, 133,-383,1204,3146,-591,215,-57},
    { -5,  61,-185, 544,3518,-384,139,-40},
    {  0,   0,   0,   0,3648,   0,  0,  0},
    {-40, 139,-384,3518, 544,-185, 61, -5},
    {-57, 215,-591,3146,1204,-383,133,-19}
};

/* TEMP advances at 44.1 kHz, including holds. Select eight distinct
 * 37.8 kHz inputs from ten tick positions and zero the unused weights. */
static const uint8_t delay[7][8] = {
    {0,1,3,4,5,6,7,8}, {0,1,2,4,5,6,7,8}, {0,1,2,3,5,6,7,8},
    {0,1,2,3,4,6,7,8}, {0,1,2,3,4,5,7,8}, {1,2,3,4,5,6,8,9},
    {0,2,3,4,5,6,7,9}
};

/* Positive high byte = phase << 4 | rightFilter << 2 | leftFilter. */
static void movie_tables(volatile int16_t *ram) {
    static const int8_t filter[4][2] = {{0,0},{60,0},{115,-52},{98,-55}};
    for (int k=0; k<112; ++k) {
        int phase=k>>4;
        for (int ch=0; ch<2; ++ch) {
            int f=(k>>(2*ch))&3;
            ram[madrs[ch ? AR : AL]+k]=phase ? filter[f][0]*256 : 64*256;
            ram[madrs[ch ? BR : BL]+k]=phase ? filter[f][1]*256 : 0;
        }
        ram[madrs[MASK]+k]=phase ? 0 : -32768;
        ram[madrs[PHASE]+k]=(112+2*(6-phase))*256;
    }
    for (int n=0; n<7; ++n) {
        int w[10]={0};
        for (int j=0; j<8; ++j) w[delay[n][j]]=fir[n][j];
        for (int j=0; j<10; ++j)
            ram[madrs[AL+j/2]+112+2*n+(j&1)]=w[j]*8;
    }
    ram[madrs[ONE]]=1;
}

/* Index the original stereo byte in a 256-word table for each shift. */
static void movie_deltas(volatile int16_t *lut) {
    for (int i=0; i<4096; ++i) {
        int l=i&15, r=(i>>4)&15;
        lut[i]=((l<8 ? l : l-16)*4096)>>(i>>8);
        lut[4096+i]=((r<8 ? r : r-16)*4096)>>(i>>8);
    }
}
#endif
