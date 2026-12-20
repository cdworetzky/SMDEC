/* BS v2. A column begins at the first visible macroblock.
 * Words are little endian on disc. Bits are consumed from the high end. */
#include <stdint.h>
#include "mdec.h"
#include "mdec_tables.h"

typedef struct {
    int c[26][64];
    int y[48][64];
    int dc[48];
} Column;

typedef struct {
    const uint16_t *p;
    unsigned data, left;
    const uint16_t *end; /* SH-2 refill bound, byte offset 12 */
} Reader;

static inline unsigned word(const uint16_t *p) {
#ifdef __sh__
    unsigned a=*p;
    __asm__("swap.b %0,%0" : "+r"(a));
    return a;
#else
    const uint8_t *b=(const uint8_t *)p;
    return b[0]+256u*b[1];
#endif
}

static inline void eat(Reader *r, unsigned n) {
    r->data <<= n;
    r->left -= n;
    if (r->left<16) {
        r->data |= word(r->p++)<<(16-r->left);
        r->left+=16;
    }
}

#ifdef __sh__
extern int smdec_unpack(Reader *, const uint32_t *, int *, int);
#else
static inline int smdec_unpack(Reader *r, const uint32_t *w, int *out, int chroma) {
    int dc=(int)r->data>>22;
    eat(r,10);
    out[0]=dc*(chroma ? 16 : 32);
    if ((r->data>>30)==2) {
        eat(r,2);

        for (int j=1;j<64;++j) out[j]=0;
        return 0;
    }
    for (int j=1;j<64;++j) out[j]=0;
    unsigned pos=0;
    do {
        unsigned a=vlc[r->data>>23];
        int level;
        if (a && a<2560) {
            unsigned code=r->data;
            if (r->left==16) code|=word(r->p);
            a=vlc[a+((code>>15)&255)];
        }
        if (a) {
            level=(int16_t)a;
            pos+=(a>>16)&255;
            if ((a>>24)>16 && r->left==16) { eat(r,1); a-=1u<<24; }
            eat(r,a>>24);
        } else {
            if (r->data>>26!=1) return -1;
            eat(r,6);
            pos+=1+(r->data>>26);
            level=(int)(r->data<<6)>>22;
            eat(r,16);
        }
        if (pos>=64) return -1;
        unsigned k=w[pos];
        out[k>>24]=level*(int)(chroma ? (k>>12)&4095 : k&4095);
    } while ((r->data>>30)!=2);
    eat(r,2);
    return 1;
}

#endif
#ifdef __sh__
extern void smdec_transform(int *);
#else
static inline int mul(int a, int factor) { return (a*factor+2048)>>12; }

/* Scaled AAN, with the input factors folded into dequantization. */
static void smdec_transform(int *data) {
    int tmp[64];
    const int *in=data;
    int *out=tmp;
    for (int pass=0;pass<2;++pass) {
        for (int i=0;i<8;++i) {
            const int *p=in+i;
            int *d=out+8*i;
            int a=p[0],b=p[8],c=p[16],e=p[24],f=p[32],g=p[40],h=p[48],j=p[56];
            if (!(b|c|e|f|g|h|j)) {
                d[0]=d[1]=d[2]=d[3]=d[4]=d[5]=d[6]=d[7]=a;
                continue;
            }
            int u=c+h,v=mul(c-h,5793)-u;
            int t0=a+f+u,t3=a+f-u,t1=a-f+v,t2=a-f-v;
            int z=e-g,r=b-j,m=mul(r-z,7568);
            int t7=b+j+e+g;
            int t6=mul(z,10703)+m-t7;
            int t5=mul(b+j-e-g,5793)-t6;
            int t4=mul(r,4433)-m+t5;
            d[0]=t0+t7; d[7]=t0-t7;
            d[1]=t1+t6; d[6]=t1-t6;
            d[2]=t2+t5; d[5]=t2-t5;
            d[4]=t3+t4; d[3]=t3-t4;
        }
        in=tmp; out=data;
    }
}

#endif
#ifndef __sh__
static void chroma_idct(int *p) {
    int tmp[64];
    for (int pass=0;pass<2;++pass) {
        int *in=pass?tmp:p, *out=pass?p:tmp;
        for (int y=0;y<8;++y) for (int x=0;x<8;++x) {
            int64_t sum=0;
            for (int k=0;k<8;++k) sum+=(int64_t)in[8*x+k]*matrix[8*y+k];
            out[8*y+x]=sum>>16;
        }
    }
}
#else
#define SCU(r) (*(volatile uint32_t *)(0x25fe0000+(r)))
#define CONTROL SCU(0x80)
#define ADDRESS SCU(0x88)
#define DATA SCU(0x8c)
#define BUSY 0x10000
/* Either CPU can submit a column. Serialize only the register transaction.
 * A changed serial means our in-place DMA is already finished. */
#define QUEUE ((volatile unsigned *)0x260eb020)
static unsigned dispatch(Column *col, int *first) {
    unsigned cpu=((uintptr_t)col!=0x060e0000);
    QUEUE[cpu]=1;
    QUEUE[2]=cpu;
    unsigned timeout=200000;
    while (QUEUE[1-cpu] && QUEUE[2]==cpu && --timeout) {}
    if (!timeout) { QUEUE[cpu]=0; return 0; }
    /* Keep decoding luma while the previous chroma job finishes. */
    while ((CONTROL&BUSY) && *first<44) {
        int n=(*first)++;
        if (!col->dc[n]) smdec_transform(col->y[n]);
        else for (int x=1;x<64;++x) col->y[n][x]=col->y[n][0];
    }
    while ((CONTROL&BUSY) && --timeout) {}
    if (!timeout) { QUEUE[cpu]=0; return 0; }
    unsigned ticket=++QUEUE[3];
    ADDRESS=8+3*64;
    DATA=((uintptr_t)col->c&0x07ffffff)>>2;
    DATA=((uintptr_t)col->c&0x07ffffff)>>2;
    DATA=26;
    CONTROL=BUSY|0x8000;
    QUEUE[cpu]=0;
    return ticket;
}
#endif

static inline int clamp(int y) {
    if ((unsigned)y>255) return y<0?0:255;
    return y;
}
static inline unsigned rgb(int y,int r,int g,int b) {
    y=(y+64)>>7;
    return 0x8000 | (clamp(y+r)>>3) | ((clamp(y+g)&248)<<2) | ((clamp(y+b)&248)<<7);
}

#ifdef __sh__
extern void smdec_paint(volatile uint32_t *, const int *, const int *, const int *);
#define COLOR ((volatile uint16_t *)0x25c00000)
static void color_table(void) {
    *(volatile uint16_t *)0x25d00004=0;
    for (int v=-32;v<32;++v) for (int u=-16;u<16;++u) {
        int r=128+((359*v*4)>>8),g=128-((88*u*8+183*v*4)>>8),b=128+((454*u*8)>>8);
        for (int y=0;y<128;++y)
            COLOR[((v&63)<<12)+((u&31)<<7)+y]=rgb(((int8_t)(y*2)*2+2)*128,r,g,b);
    }
}
#else
static void smdec_paint(volatile uint32_t *dst, const int *y, const int *cr, const int *cb) {
    for (int i=0;i<4;++i) {
        for (int j=0;j<4;++j) {
            int u=(cb[j]+4)>>3,v=(cr[j]+4)>>3;
            int r=128+((359*v)>>8),g=128-((88*u+183*v)>>8),b=128+((454*u)>>8);
            const int *a=y+2*j;
            dst[j]=(rgb(a[0],r,g,b)<<16)|rgb(a[1],r,g,b);
            dst[j+256]=(rgb(a[8],r,g,b)<<16)|rgb(a[9],r,g,b);
        }
        y+=16; cr+=8; cb+=8; dst+=512;
    }
}

#endif

static int column(Column *col, volatile uint32_t *dst, const uint16_t *stream,
                  const uint32_t *weights_q,unsigned offset, int use_dsp, const uint16_t *end) {
    const uint16_t *p=stream+(offset>>4);
    if (end && end-p<3) return 0;
    Reader r={p+2,(word(p)<<16)|word(p+1),32,end};
    eat(&r,offset&15);
#ifdef __sh__
    r.left=(r.left-16)*4;
    const uint32_t *cw=chroma+(weights_q-luma);
#else
    const uint32_t *cw=weights_q;
#endif
    int n=0, junk[64];
    for (int m=0;m<13;++m) {
#ifdef __sh__
        if (m==6 && (uintptr_t)col==0x060e0000 && !smdec_present(0)) return 0;
#endif
        for (int k=0;k<2;++k)
            if (smdec_unpack(&r,cw,col->c[m*2+k],use_dsp)<0) return 0;
        for (int k=0;k<4;++k) {
            if (!m && k<2) {
                if (smdec_unpack(&r,weights_q,junk,0)<0) return 0;
                continue;
            }
            if (m==12 && k>=2) break;
            int ac=smdec_unpack(&r,weights_q,col->y[n],0);
            if (ac<0) return 0;
            col->dc[n++]=!ac;
        }
    }
    int first=0;
#ifdef __sh__
    if ((uintptr_t)col==0x060e0000 && !smdec_present(0)) return 0;
    unsigned ticket=dispatch(col,&first);
    if (!ticket) return 0;
#endif
    for (int j=first;j<48;++j) {
#ifdef __sh__
        if (!(j&15) && (uintptr_t)col==0x060e0000 && !smdec_present(0)) return 0;
#endif
        int *y=col->y[j];
        if (!col->dc[j]) smdec_transform(y);
        else for (int x=1;x<64;++x) y[x]=y[0];
    }
#ifdef __sh__
    if ((uintptr_t)col==0x060e0000 && !smdec_present(0)) return 0;
#endif
    const int (*colors)[64]=col->c;
#ifdef __sh__
    if (use_dsp) {
        unsigned timeout=200000;
        while (QUEUE[3]==ticket && (CONTROL&BUSY) && --timeout) {}
        if (!timeout) return 0;
        colors=(const int (*)[64])((uintptr_t)col->c|0x20000000);
    }
#else
    if (use_dsp) for (int j=0;j<26;++j) chroma_idct(col->c[j]);
#endif
    if (!use_dsp) {
        for (int j=0;j<26;++j) {
            int *c=col->c[j];
            smdec_transform(c);
            for (int k=0;k<64;++k) c[k]=(c[k]+8)>>4;
        }
    }
    for (int j=0;j<48;++j) {
        int m=(j+2)>>2;
        int ofs=(((j+2)&2)<<4)+((j&1)<<2);
#ifdef __sh__
        /* Two adjacent 8x8 RGB555 cells in the 40-cell-wide map. */
        volatile uint32_t *tile=dst+(j>>1)*1280+(j&1)*32;
#else
        volatile uint32_t *tile=dst+(j>>1)*2048+(j&1)*4;
#endif
        smdec_paint(tile,col->y[j],colors[m*2]+ofs,colors[m*2+1]+ofs);
    }
    return 1;
}

#ifndef __sh__
int smdec_reference(uint32_t *out,const uint8_t *packet, int split) {
    Column scratch;
    for (unsigned i=0;i<20;++i) {
        const uint8_t *s=packet+16+i*4;
        unsigned pos=(s[0]<<24)|(s[1]<<16)|(s[2]<<8)|s[3];
        if (!column(&scratch,out+i*8,(const uint16_t *)(packet+2804),
                    weights+64*(packet[15]-1),pos,i<(unsigned)split,0)) return 0;
    }
    return 1;
}
#else
/* Movie-only scratch below the master stack, above the linker guard. */
#define SCRATCH ((Column *)0x060e0000)
#define MAIL ((volatile Mail *)0x260eb000)
#define REG8(a) (*(volatile uint8_t *)(a))
#define ENTRY (*(void (*volatile *)(void))0x26000250)
typedef struct {
    const uint32_t *packet;
    volatile uint32_t *page;
    unsigned request, done, ok, alive, exit;
} Mail;
_Static_assert(sizeof(Column)*2<=0xb000,"Movie overlap");
extern void smdec_movie_worker_entry(void);
static void (*old_entry)(void);
static int started;

static int worker_command(unsigned code) {
    unsigned t=500000;
    while ((REG8(0x20100063)&1) && --t) {}
    if (!t) return 0;
    REG8(0x20100063)=1;
    REG8(0x2010001f)=code;
    while ((REG8(0x20100063)&1) && --t) {}
    return t!=0;
}

static int decode_part(const uint32_t *p,volatile uint32_t *page,int second) {
    /* Streaming overwrites the byte ring in place. Invalidate both caches before
     * reusing a packet on a new revolution. */
    uintptr_t limit=(uintptr_t)p+((const volatile uint32_t *)((uintptr_t)p|0x20000000))[2];
    for (uintptr_t a=(uintptr_t)p&~15u;a<limit;a+=16)
        *(volatile uint32_t *)(a|0x40000000)=0;
    const uint32_t *w=luma+(p[3]-1)*64;
    for (int x=second;x<20;x+=2) {
        if (!column(SCRATCH+second,page+x*64,
                    (const uint16_t *)(p+701),w,p[4+x],1,(const uint16_t *)limit)) return 0;
        if (!second && !smdec_service()) return 0;
    }
    return 1;
}

void smdec_movie_worker(void) {
    MAIL->alive=1;
    for (;;) {
        while (MAIL->request==MAIL->done && !MAIL->exit) {}
        if (MAIL->exit) break;
        MAIL->ok=decode_part(MAIL->packet,MAIL->page,1);
        MAIL->done=MAIL->request;
    }
    MAIL->alive=0;
    for (;;) {}
}

int smdec_start(void) {
    QUEUE[0]=QUEUE[1]=QUEUE[3]=0;
    color_table();
    CONTROL=0x8000;
    for (unsigned i=0;i<sizeof dsp_program/4;++i) SCU(0x84)=dsp_program[i];
    ADDRESS=0;
    for (int i=0;i<64;++i) DATA=matrix[i];
    ADDRESS=192;
    for (int i=0;i<8;++i) DATA=8*i;
    if (!worker_command(3)) return 0;
    old_entry=ENTRY;
    MAIL->request=MAIL->done=MAIL->exit=MAIL->alive=0;
    ENTRY=smdec_movie_worker_entry;
    started=1;
    if (!worker_command(2)) return 0;
    unsigned t=500000;
    while (!MAIL->alive && --t) {}
    return t!=0;
}

void smdec_stop(void) {
    if (started) {
        MAIL->exit=1;
        unsigned t=500000;
        while (MAIL->alive && --t) {}
        worker_command(3);
        ENTRY=old_entry;
        started=0;
    }
    CONTROL=0x8000;
}

void smdec_begin(volatile uint32_t *page,const uint32_t *p) {
    MAIL->page=page;
    MAIL->packet=p;
    ++MAIL->request;
}
int smdec_finish(void) {
    if (!decode_part(MAIL->packet,MAIL->page,0)) return 0;
    unsigned t=500000;
    while (MAIL->done!=MAIL->request && --t) {}
    return t && MAIL->ok;
}
#endif
