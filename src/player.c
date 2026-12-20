/* One exclusive playback session. Ring positions are absolute byte counts.
 * The master owns all state here. Only packet and page pointers cross CPUs. */
#include "smdec.h"
#include "mdec.h"
#include "movie_audio.h"

enum { RING_BYTES=512*1024, BATCH_BYTES=64*2048, MAX_PACKET=21000 };
#ifndef SMDEC_TEST
#define MOVIE_RING ((uint8_t *)0x00250000)
#define UNCACHED 0x20000000u
#define MOVIE_PAGE(n) ((volatile uint32_t *)(0x25e00000u+0x20000u*(n)))
#define VDP2(off) (*(volatile uint16_t *)(0x25f80000u+(off)))
#endif
#define RING_PTR(off) (MOVIE_RING+((off)&(RING_BYTES-1)))
#define RAW(off) ((const volatile uint32_t *)((uintptr_t)RING_PTR(off)|UNCACHED))

static const smdec_source *source;
static smdec_callback on_frame;
static void *user_data;
static unsigned movie_length, offsets[128];
static unsigned ready,pending,read_bytes,end_offset,displayed;
static unsigned decoded,sound,last_tick,stalled;
static smdec_result outcome;

static int fail(smdec_result error) {
    if (!outcome) outcome=error;
    return 0;
}

static unsigned be32(const volatile uint32_t *p) {
#ifdef __sh__
    return *p;
#else
    const volatile uint8_t *b=(const volatile uint8_t *)p;
    return ((unsigned)b[0]<<24)|(b[1]<<16)|(b[2]<<8)|b[3];
#endif
}

/* Copy only the wrapped suffix. The mirror directly follows the ring. */
static void mirror(unsigned at, unsigned bytes) {
    int tail=(int)((at&(RING_BYTES-1))+bytes)-RING_BYTES;
    const volatile uint32_t *base=RAW(0);
    volatile uint32_t *extra=(volatile uint32_t *)(base+RING_BYTES/4);
    for (int i=0;i<tail/4;++i) extra[i]=base[i];
}

static int index_frames(void) {
    while (ready<movie_length && end_offset+16<=read_bytes) {
        unsigned at=end_offset;
        mirror(at,16);
        const volatile uint32_t *p=RAW(at);
        unsigned size=be32(p+2), q=be32(p+3);
        if (be32(p)!=0x42535632 || be32(p+1)!=ready || size<5508 ||
            size>MAX_PACKET || (size&3) || q<1 || q>9 || at+size>source->bytes)
            return fail(SMDEC_BAD_STREAM);
        if (at+size>read_bytes) break;
        mirror(at,size);
        if ((be32(p+699)&65535)!=0x0038 || be32(p+700)!=(q<<24|0x200))
            return fail(SMDEC_BAD_STREAM);
        unsigned previous=0;
        for (unsigned x=0;x<20;++x) {
            unsigned pos=be32(p+4+x);
            /* 90 blocks per column, 6 skipped. Each needs at least
             * a ten-bit DC and a two-bit EOB, even outside the crop. */
            if (pos<previous+(x ? 1080 : 72) || pos>(size-2804)*8-84*12)
                return fail(SMDEC_BAD_STREAM);
            previous=pos;
        }
        offsets[ready++&127]=at;
        end_offset+=size;
    }
    if ((ready==movie_length && end_offset!=source->bytes) ||
        (read_bytes==source->bytes && ready!=movie_length))
        return fail(SMDEC_BAD_STREAM);
    return 1;
}

static unsigned plane(unsigned n) { return 24+n%3; }

/* Two-word pattern names select 960 RGB555 cells per picture. Three
 * complete pages fit, so the CPUs can start work during presentation. */
static void setup_pages(void) {
    VDP2(0)=0;
    for (unsigned i=0x0e;i<=0x11e;i+=2) VDP2(i)=0;
    for (unsigned i=0x10;i<0x20;i+=2) VDP2(i)=0xeeee;
    VDP2(0x78)=VDP2(0x7c)=1;
    VDP2(0xf8)=6;
    VDP2(0x20)=0x101;
    VDP2(0x28)=0x30;
    VDP2(0x30)=0;
    VDP2(0x40)=plane(0);
    VDP2(0x10)=0x4444;
    VDP2(0x18)=0x4444;
    VDP2(0x1c)=0x00ee;
    for (unsigned i=0;i<32;++i) MOVIE_PAGE(0)[960*32+i]=0x80008000;
    for (unsigned n=0;n<3;++n) {
        volatile uint32_t *map=MOVIE_PAGE(0)+0x18000+0x1000*n;
        for (unsigned y=0;y<28;++y) for (unsigned x=0;x<40;++x)
            map[y*64+x]=(y<2 || y>=26) ? 960*4 : n*4096+((y-2)*40+x)*4;
    }
}
/* One outstanding request. Keep even the displayed packet until the flip,
 * so no read can overwrite a worker's input. 128 slots cover the ring
 * even at the minimum packet size (5508 bytes). */
static int pump_disc(void) {
    int state;
    if (!pending) {
        if (read_bytes==source->bytes ||
            read_bytes-offsets[displayed&127]>RING_BYTES-BATCH_BYTES)
            return 1;
        unsigned bytes=source->bytes-read_bytes;
        if (bytes>BATCH_BYTES) bytes=BATCH_BYTES;
        state=source->read(source->context,RING_PTR(read_bytes),bytes);
        if (state<0) return fail(SMDEC_IO_ERROR);
        pending=bytes;
    } else {
        if (!source->poll) return fail(SMDEC_IO_ERROR);
        state=source->poll(source->context);
        if (state<0) return fail(SMDEC_IO_ERROR);
    }
    if (!state) return 1;
    read_bytes+=pending;
    pending=0;
    return index_frames();
}

static int notify(unsigned ticks) {
    if (smdec_audio_status()&0x80000000) return fail(SMDEC_AUDIO_ERROR);
    if (on_frame && on_frame(user_data,displayed,ticks)) return fail(SMDEC_SKIPPED);
    return 1;
}

int smdec_present(int wait) {
    if (displayed>=decoded) return 1;
    if (!wait && !(VDP2(4)&8)) return 1;
    unsigned ticks=smdec_audio_ticks();
    unsigned deadline=(displayed+1)*MOVIE_TICKS;
    /* A page is latched on the upcoming scanout. Poll between pieces of
     * the next picture and block only when all three pages are occupied. */
    if (!wait && (ticks+500<deadline || ticks-last_tick<400)) return 1;
    for (;;) {
        if ((VDP2(4)&8) && (ticks+500<deadline || ticks-last_tick<350))
            while (VDP2(4)&8) {}
        /* Asynchronous reads need servicing. Keep the CD block draining
         * even when both future pictures are already decoded. */
        while (!(VDP2(4)&8)) {
            if (!pump_disc()) return 0;
        }
        ticks=smdec_audio_ticks();
        if (ticks+500>=deadline) break;
        if (ticks==last_tick && ++stalled>12) return fail(SMDEC_AUDIO_ERROR);
        last_tick=ticks;
    }
    stalled=0;
    last_tick=ticks;
    VDP2(0x40)=plane(++displayed);
    return notify(ticks);
}

int smdec_service(void) {
    return smdec_present(0) && pump_disc();
}

/* Late completion is allowed up to the audio deadline for this picture. */
static int wait_for_packet(unsigned n) {
    unsigned limit=50000;
    while (n>=ready) {
        if (!smdec_service()) return 0;
        if (smdec_audio_status()&0x80000000) return fail(SMDEC_AUDIO_ERROR);
        if (!--limit || smdec_audio_ticks()>=n*MOVIE_TICKS) return fail(SMDEC_STARVED);
    }
    return 1;
}

static int queue_sound(void) {
    while (sound<ready && sound<displayed+MOVIE_AUDIO_FRAMES) {
        const uint16_t *xa=(const uint16_t *)(RAW(offsets[sound&127])+24);
        if (!smdec_audio_write(sound,xa)) return fail(SMDEC_AUDIO_ERROR);
        ++sound;
    }
    return 1;
}

static int decode(unsigned n) {
    smdec_begin(MOVIE_PAGE(n%3),(const uint32_t *)RING_PTR(offsets[n&127]));
    if (!smdec_finish()) return fail(SMDEC_DECODE_ERROR);
    decoded=n;
    return 1;
}

smdec_result smdec_play(const smdec_source *input, unsigned frames,
                        smdec_callback callback, void *user) {
    if (source) return SMDEC_BUSY;
    if (!input || !input->read || !frames || frames>SMDEC_MAX_FRAMES ||
        (!!input->poll!=!!input->cancel)) return SMDEC_BAD_ARGUMENT;
    if (input->bytes<frames*5508 || input->bytes>frames*MAX_PACKET || (input->bytes&3))
        return SMDEC_BAD_STREAM;
    source=input;
    on_frame=callback;
    user_data=user;
    movie_length=frames;
    ready=pending=read_bytes=end_offset=displayed=offsets[0]=0;
    decoded=sound=last_tick=stalled=0;
    outcome=SMDEC_OK;
    unsigned limit=500000;
    int video=0;
    while (read_bytes<3*BATCH_BYTES && read_bytes<input->bytes) {
        if (!--limit) { fail(SMDEC_IO_ERROR); goto done; }
        if (!pump_disc()) goto done;
    }
    if (!smdec_audio_init()) { fail(SMDEC_AUDIO_ERROR); goto done; }
    if (!queue_sound()) goto done;
    video=1;
    setup_pages();
    if (!smdec_start()) { fail(SMDEC_WORKER_ERROR); goto done; }
    if (!decode(0) || (frames>1 && !decode(1))) goto done;
    VDP2(0)=0x8000;
    if (!smdec_audio_start(frames)) { fail(SMDEC_AUDIO_ERROR); goto done; }
    if (!notify(smdec_audio_ticks())) goto done;
    while (displayed+1<frames) {
        if (decoded+1<frames && decoded-displayed<2) {
            unsigned n=decoded+1;
            if (!wait_for_packet(n) || !decode(n)) goto done;
        } else if (!smdec_present(1)) goto done;
        if (!queue_sound()) goto done;
    }
    limit=500000;
    while (smdec_audio_ticks()<frames*MOVIE_TICKS && --limit) {}
    if (!limit || (smdec_audio_status()&0x80000000)) fail(SMDEC_AUDIO_ERROR);
done:
    if (video) {
        VDP2(0)=0;
        smdec_stop();
    }
    smdec_audio_stop();
    if (pending && input->cancel) input->cancel(input->context);
    source=0;
    return outcome;
}
