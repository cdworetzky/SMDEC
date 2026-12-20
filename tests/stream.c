/* Exercise the production player with a delayed source and fake devices. */
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#define SMDEC_TEST
static uint32_t ring[(512*1024+21000)/4], vram[0x80000/4];
static uint16_t regs[0x120/2];
#define MOVIE_RING ((uint8_t *)ring)
#define UNCACHED 0
#define MOVIE_PAGE(n) (vram+0x8000*(n))
#define VDP2(off) regs[(off)/2]
#include "../src/player.c"

enum { FRAMES=240 };
static uint8_t movie[MAX_PACKET*FRAMES];
static unsigned total, position, calls, delay, cancel_count, broken;
static unsigned ticks, playing, video, written, shown, stop_at, fault;
static unsigned frame_pos[FRAMES+1];
static smdec_source stream;

static int read_next(void *ctx, void *dest, unsigned bytes) {
    assert(ctx==movie && bytes && bytes<=BATCH_BYTES);
    assert(position+bytes<=stream.bytes);
    memcpy(dest,movie+position,bytes);
    position+=bytes;
    calls=0;
    return !delay;
}

static int poll(void *ctx) {
    assert(ctx==movie);
    if (++calls==delay) VDP2(4)=8;
    return broken ? -1 : calls==delay;
}

static void cancel(void *ctx) { assert(ctx==movie); ++cancel_count; }
int smdec_audio_init(void) { ticks=written=0; return 1; }
int smdec_audio_write(unsigned n, const uint16_t *data) {
    assert(n==written++ && !memcmp(data,movie+frame_pos[n]+96,2700));
    return 1;
}
int smdec_audio_start(unsigned frames) { playing=1; return 1; }
unsigned smdec_audio_ticks(void) {
    if (playing) ticks+=MOVIE_TICKS;
    return ticks;
}
unsigned smdec_audio_status(void) { return fault; }
void smdec_audio_stop(void) { playing=0; }
int smdec_start(void) { video=1; return 1; }
void smdec_stop(void) { video=0; }
void smdec_begin(volatile uint32_t *page,const uint32_t *packet) {
    unsigned n=be32(packet+1);
    assert(page==MOVIE_PAGE(n%3));
    assert(!memcmp(packet,movie+frame_pos[n],frame_pos[n+1]-frame_pos[n]));
}
int smdec_finish(void) { return smdec_service(); }
static int presented(void *ctx, unsigned frame, unsigned clock) {
    assert(frame==shown++ && ctx==movie);
    assert(smdec_play(&stream,1,0,0)==SMDEC_BUSY);
    return frame==stop_at;
}

static smdec_result play(unsigned count,unsigned size) {
    position=shown=cancel_count=0;
    VDP2(4)=8;
    stream=(smdec_source){movie,size,read_next,poll,cancel};
    smdec_result result=smdec_play(&stream,count,presented,movie);
    assert(!playing && !video && !source);
    return result;
}

static void delayed_read(void) {
    /* A read still in flight is not EOF. Test both the decode wait
     * and the path that pumps reads before a queued VBlank flip. */
    source=&stream;
    stream.bytes=total;
    movie_length=FRAMES;
    position=ready=displayed=decoded=read_bytes=pending=end_offset=offsets[0]=0;
    outcome=SMDEC_OK;
    on_frame=0;
    delay=7;
    ticks=0;
    assert(wait_for_packet(1) && calls==7 && ready>1);
    unsigned n=ready;
    ticks=n*MOVIE_TICKS;
    assert(!wait_for_packet(n) && outcome==SMDEC_STARVED);
    outcome=SMDEC_OK;
    decoded=1;
    ticks=MOVIE_TICKS;
    last_tick=VDP2(4)=0;
    assert(smdec_present(1) && calls==7 && ready>n && displayed==1);
    source=0;
}

int main(int argc, char **argv) {
    assert(argc==2);
    FILE *f=fopen(argv[1],"rb");
    assert(f);
    total=fread(movie,1,sizeof movie,f);
    fclose(f);
    for (unsigned i=0;i<FRAMES;++i)
        frame_pos[i+1]=frame_pos[i]+be32((uint32_t *)(movie+frame_pos[i]+8));
    assert(frame_pos[FRAMES]==total && total>7*RING_BYTES);
    stop_at=999;
    assert(play(1,frame_pos[1])==SMDEC_OK && shown==1 && written==1);
    assert(play(2,frame_pos[2])==SMDEC_OK && shown==2 && written==2);
    assert(play(FRAMES,total)==SMDEC_OK && shown==FRAMES && written==FRAMES);
    assert(play(FRAMES-1,total)==SMDEC_BAD_STREAM);
    assert(play(FRAMES,total-4)==SMDEC_BAD_STREAM);
    assert(play(0,0)==SMDEC_BAD_ARGUMENT);
    for (int i=0;i<4;++i) {
        unsigned at=(unsigned[]){0,7,15,16}[i];
        movie[at]^=255;
        assert(play(1,frame_pos[1])==SMDEC_BAD_STREAM);
        movie[at]^=255;
    }
    delay=3;
    stop_at=0;
    assert(play(FRAMES,total)==SMDEC_SKIPPED && cancel_count==1);
    broken=1;
    assert(play(FRAMES,total)==SMDEC_IO_ERROR && cancel_count==1);
    broken=0;
    fault=0x80000000;
    assert(play(1,frame_pos[1])==SMDEC_AUDIO_ERROR);
    fault=0;
    delayed_read();
    return 0;
}
