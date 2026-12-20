#include <SEGA_GFS.H>
#include "smdec.h"

static int read_next(void *context, void *dest, unsigned bytes) {
    unsigned sectors=(bytes+2047)/2048;
    /* Ring capacity is reserved in whole sectors, even for the last read. */
    return GFS_NwFread((GfsHn)context,sectors,dest,sectors*2048)<0 ? -1 : 0;
}

static int service(void *context) {
    GfsHn file=(GfsHn)context;
    if (GFS_NwExecOne(file)==GFS_SVR_ERROR) return -1;
    return GFS_NwIsComplete(file) ? 1 : 0;
}

static void cancel(void *context) { GFS_NwStop((GfsHn)context); }

smdec_result smdec_play_file(const char *name, unsigned frames,
                             smdec_callback callback, void *user) {
    if (!name || !*name || !frames || frames>SMDEC_MAX_FRAMES)
        return SMDEC_BAD_ARGUMENT;
    int id=GFS_NameToId((Sint8 *)name);
    if (id<0) return SMDEC_IO_ERROR;
    GfsHn file=GFS_Open(id);
    if (!file) return SMDEC_IO_ERROR;
    GFS_SetTmode(file,GFS_TMODE_CPU);
    GFS_SetTransPara(file,4);
    Sint32 fid,fn,bytes,attr;
    GFS_GetFileInfo(file,&fid,&fn,&bytes,&attr);
    smdec_source source={file,bytes,read_next,service,cancel};
    smdec_result result=smdec_play(&source,frames,callback,user);
    GFS_Close(file);
    return result;
}
