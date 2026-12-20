/* Standalone GFS integration test. Mailbox is only for the test host. */
#include <SEGA_GFS.H>
#include <stdint.h>
#include "smdec.h"

static GfsDirName names[8];
static GfsDirTbl dir;
static uint32_t workspace[(GFS_WORK_SIZE(2)+3)/4];
extern uint32_t zero_begin[],zero_end[];
#define REPORT ((volatile uint32_t *)0x20200000)

static int presented(void *user, unsigned frame, unsigned ticks) {
    REPORT[2]=frame+1;
    REPORT[3]=ticks;
    return frame==(unsigned)SKIP_AT;
}

static void halt(unsigned code) {
    REPORT[1]=code;
    for (;;) {}
}

/* The example links only CPU-mode GFS. Fail if a DMA path is selected. */
void DMA_ScuSetPrm(void) { halt(101); }
void DMA_ScuStart(void) { halt(102); }
void DMA_ScuGetStatus(void) { halt(103); }
void CSH_Purge(void) { halt(104); }
void slDMAXCopy(void) { halt(105); }
void slDMAStatus(void) { halt(106); }

void boot(void) {
    for (uint32_t *p=zero_begin;p<zero_end;++p) *p=0;
    REPORT[1]=REPORT[2]=REPORT[3]=0;
    REPORT[0]=0x534d4443;
    GFS_DIRTBL_TYPE(&dir)=GFS_DIR_NAME;
    GFS_DIRTBL_DIRNAME(&dir)=names;
    GFS_DIRTBL_NDIR(&dir)=8;
    if (GFS_Init(2,workspace,&dir)<2) halt(100);
    smdec_result result=smdec_play_file("MOVIE.BSV",MOVIE_FRAMES,presented,0);
    halt(1+result);
}
