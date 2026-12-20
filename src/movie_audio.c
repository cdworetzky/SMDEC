/* Exclusive SCSP and sound CPU driver for movie playback. */
#include <stdint.h>
#include "movie_audio.h"
#include "movie_dsp.h"

#define SOUND_RAM ((volatile uint16_t *)0x25a00000)
#define SCSP ((volatile uint16_t *)0x25b00000)
#define SLOT(s,r) SCSP[((s)*0x20+(r))/2]
#define COMMON SCSP[0x400/2]
#define SMPC_BUSY (*(volatile uint8_t *)0x20100063)
#define SMPC_COMMAND (*(volatile uint8_t *)0x2010001f)

/* Addresses in the 68000 map, shared with movie_feed.s. */
enum { READY=0x100, FIRST=0x102, RUN=0x104, DONE=0x106, FAULT=0x108,
       LOW=0x10a, LIMIT=0x10c, CODE=0x400, STACK=0x2000, LUT=0x4000, PAGES=0x10000, DSP=0x20000 };
#define WORD(a) SOUND_RAM[(a)/2]
#define POSITION SOUND_RAM[DSP/2+madrs[CLOCK_OUT]]
extern const uint16_t smdec_feed_image[], smdec_feed_end[];
_Static_assert(PAGES+MOVIE_AUDIO_FRAMES*MOVIE_AUDIO_BYTES<=DSP &&
               DSP+0x20000<=0x80000, "Movie sound RAM overflow");
static unsigned active, ticks, previous;

static int idle(void) {
    for (unsigned t=0; t<100000; ++t)
        if (!(SMPC_BUSY&1)) return 1;
    return 0;
}

static int command(uint8_t id) {
    if (!idle()) return 0;
    SMPC_BUSY=1;
    SMPC_COMMAND=id;
    return idle();
}

static void clear_program(void) {
    /* Disable all writes before changing RAM addresses. */
    for (unsigned i=0; i<128; ++i) SCSP[0x800/2+4*i+2]=0;
    for (unsigned i=0; i<512; ++i) SCSP[0x800/2+i]=0;
}

int smdec_audio_init(void) {
    active=ticks=0;
    if (!command(7) || !idle()) return 0; /* SNDOFF */
    COMMON=0x200;
    for (unsigned s=0; s<32; ++s) {
        for (unsigned r=0; r<=0x16; r+=2) SLOT(s,r)=0;
        SLOT(s,10)=31;
    }
    SLOT(0,0)=0x1000;
    clear_program();
    for (unsigned i=0; i<CODE/2; ++i) SOUND_RAM[i]=0;
    WORD(2)=STACK;
    WORD(6)=CODE;
    WORD(LOW)=0x7fff;
    for (const uint16_t *p=smdec_feed_image; p<smdec_feed_end; ++p)
        SOUND_RAM[CODE/2+(p-smdec_feed_image)]=*p;
    movie_deltas((volatile int16_t *)(SOUND_RAM+LUT/2));
    /* MDEC runs even with empty MPRO. Seed every possible clock position.
     * The producer replaces all four lanes as the clock advances. */
    for (unsigned i=0; i<32768; ++i) SOUND_RAM[DSP/2+i]=0x8000+2*i;
    movie_tables((volatile int16_t *)(SOUND_RAM+DSP/2));
    SCSP[0x402/2]=(2<<7)|(DSP>>13);
    for (unsigned i=0; i<sizeof coef/sizeof *coef; ++i)
        SCSP[0x700/2+i]=coef[i]*8;
    for (unsigned i=0; i<sizeof madrs/sizeof *madrs; ++i)
        SCSP[0x780/2+i]=madrs[i];
    for (unsigned i=0; i<2*CHANNEL_STEPS; ++i) {
        volatile uint16_t *op=SCSP+0x800/2+4*i;
        const uint16_t *p=mpro[i/CHANNEL_STEPS][i%CHANNEL_STEPS];
        op[0]=p[0]; op[1]=p[1]; op[3]=p[3]; op[2]=p[2];
    }
    SCSP[0xbfe/2]=0;
    active=1;
    return 1;
}

int smdec_audio_write(unsigned frame, const uint16_t *xa) {
    if (!active || frame>=WORD(DONE)+MOVIE_AUDIO_FRAMES) return 0;
    unsigned offset=(frame%MOVIE_AUDIO_FRAMES)*MOVIE_AUDIO_BYTES;
    for (unsigned i=0; i<MOVIE_AUDIO_BYTES/2; ++i)
        SOUND_RAM[(PAGES+offset)/2+i]=xa[i];
    WORD(READY)=frame+1;
    return 1;
}

int smdec_audio_start(unsigned frames) {
    WORD(LIMIT)=frames;
    /* Wait for the SCSP's own sample clock and the 68000's silent prefix.
     * Time out cleanly on emulators without working DSP RAM transfers. */
    unsigned pos=POSITION;
    unsigned limit=500000;
    while (POSITION==pos && --limit) {}
    if (!limit || !command(6)) return 0;
    while (!WORD(RUN) && --limit) {}
    if (!limit) return 0;
    previous=WORD(FIRST);
    while ((int16_t)(POSITION-previous)>0 && --limit) {}
    if (!limit || WORD(FAULT)) return 0;
    SLOT(0,0x16)=0xff; /* EFREG 0 hard left */
    SLOT(1,0x16)=0xef; /* EFREG 1 hard right */
    COMMON=0x20f;
    return 1;
}

unsigned smdec_audio_ticks(void) {
    unsigned pos=POSITION;
    ticks+=((previous-pos)&0xffff)>>1;
    previous=pos;
    return ticks;
}

unsigned smdec_audio_status(void) {
    return ((unsigned)WORD(FAULT)<<31)|((unsigned)WORD(DONE)<<16)|(WORD(LOW)>>1);
}

void smdec_audio_stop(void) {
    if (!active) return;
    COMMON=0x200;
    SLOT(0,0x16)=SLOT(1,0x16)=0;
    command(7);
    clear_program();
    SCSP[0x402/2]=0;
    active=0;
}
