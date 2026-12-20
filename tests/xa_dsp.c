/* SCSP movie regression. Input: 30-byte stereo XA records.
 * Output: stereo PCM16 (host endian), before rate conversion or with --fir.
 * Run the production MPRO in a limited instruction model. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#endif

#include "../src/movie_dsp.h"

static int16_t lut[8192];
static int16_t ram[65536];
static int mems[32], effect[2], temp[128];
static unsigned dec;
static int filtered;

/* Subset of the Beetle Saturn SCSP interpreter semantics.
 * Check MRD to IWT latency explicitly. */
static void tick(void) {
    int acc=0, yreg=0, address=0, readback=0, due=-1;
    for (int i=0; i<sizeof mpro/sizeof mpro[0][0]; i++) {
        const uint16_t *p=mpro[i/CHANNEL_STEPS][i%CHANNEL_STEPS];
        unsigned in=p[1], op=p[2], arg=p[3];
        int history=temp[((p[0]>>8)+dec)&127];
        int input=mems[(in>>6)&31], x=in&0x8000 ? input : history;
        int y=(in>>13&3)==2 ? yreg>>11 : (in&0x2000 ? coef[(arg>>9)&63] : 0);
        int b=op&2 ? 0 : op&1 ? acc : history;
        int out=acc*((op&48)==16 ? 2 : 1);
        if (!(op&32)) out=out < -8388608 ? -8388608 : out > 8388607 ? 8388607 : out;
        else assert(out>=-8388608 && out<=8388607);
        acc=(int)(((int64_t)x*y)>>12)+(op&4 ? -b : b);
        assert(acc>=-33554432 && acc<33554432);
        if (p[0]&128) temp[(p[0]+dec)&127]=out;
        if (op&8) yreg=input;
        if (op&0x80) address=input>>16;
        if (op&EFFECT) effect[op>>8&15]=out>>8;
        if (in&32) {
            assert(i==due);
            mems[in&31]=readback;
            due=-1;
        }
        if (op&(READ|WRITE)) {
            /* Use both raw-transfer flags. Kronos 2.1.5 checks bit 15
             * while other SCSP interpreters check bit 8. */
            assert((i&1) && (arg&0x8100)==0x8100);
            unsigned addr=madrs[arg>>2&31]+(arg&2 ? address : 0)+(arg&1);
            if (!(op&TABLE)) addr=(addr+dec)&32767;
            if (op&READ) {
                assert(due==-1);
                readback=ram[addr]*256;
                due=i+2;
            }
            else ram[addr]=out>>8;
        }
    }
    assert(due==-1);
    dec=(dec-1)&32767;
}

static int consume(unsigned tick_number) {
    static int source[2][9];
    int n=tick_number%7;
    int phase=6-n;
    int old[2]={mems[LAST]>>8,mems[RLAST]>>8};
    int older[2]={mems[OLDER],mems[ROLDER]};
    tick();
    assert((uint16_t)ram[madrs[CLOCK_OUT]]==(uint16_t)(0x8000-2*tick_number));
    int16_t pcm[2]={mems[LAST]>>8,mems[RLAST]>>8};
    for (int ch=0; ch<2; ch++) {
        if (phase) {
            for (int j=8; j; --j) source[ch][j]=source[ch][j-1];
            source[ch][0]=pcm[ch];
        }
        int sum=0;
        for (int j=0; j<8; j++)
            sum+=source[ch][j+(n==5)]*fir[n][j];
        int expected=sum>>12;
        if (expected>32767) expected=32767;
        if (expected< -32768) expected=-32768;
        assert(effect[ch]>=expected-1 && effect[ch]<=expected+1);
        assert(mems[ch ? ROLDER : OLDER]==(phase ? old[ch]*256 : older[ch]));
        if (!phase) assert(pcm[ch]==old[ch]);
    }
    if (filtered) {
        int16_t output[2]={effect[0],effect[1]};
        return fwrite(output,sizeof output,1,stdout)!=1;
    }
    return phase && fwrite(pcm,sizeof pcm,1,stdout)!=1;
}

int main(int argc,char **argv) {
#ifdef _WIN32
    _setmode(_fileno(stdin),_O_BINARY);
    _setmode(_fileno(stdout),_O_BINARY);
#endif
    filtered=argc==2 && !strcmp(argv[1],"--fir");
    movie_tables(ram);
    movie_deltas(lut);
    unsigned char record[30];
    unsigned produced=0, consumed=0;
    int phase=6;
    size_t length;
    while ((length=fread(record,1,sizeof record,stdin))==sizeof record) {
        if (record[0]>=64 || record[1]>=64) return 1;
        for (int j=0; j<28 || !phase; ) {
            /* Fill two frames initially, then refill one frame at a time. */
            if (produced-consumed==2*2940) {
                for (int k=0; k<2940; k++) if (consume(consumed++)) return 1;
            }
            int code=phase ? record[j+2] : 0;
            int filters=(record[0]>>4)|((record[1]>>4)<<2);
            ram[(madrs[CLOCK_IN]-produced)&32767]=0x8000-2*produced;
            ram[(madrs[CONTROL]-produced)&32767]=(phase*16+filters)*256;
            for (int ch=0; ch<2; ch++)
                ram[(madrs[ch]-produced)&32767]=lut[ch*4096+(record[ch]&15)*256+code];
            produced++;
            if (phase) j++;
            phase=phase ? phase-1 : 6;
        }
    }
    while (consumed<produced) if (consume(consumed++)) return 1;
    return length || ferror(stdin) || fflush(stdout);
}
