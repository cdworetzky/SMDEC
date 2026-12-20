#ifndef SMDEC_H
#define SMDEC_H

#ifdef __cplusplus
extern "C" {
#endif

enum { SMDEC_WIDTH=320, SMDEC_HEIGHT=192, SMDEC_FPS=15, SMDEC_MAX_FRAMES=32767 };

typedef enum {
    SMDEC_OK=0, SMDEC_SKIPPED, SMDEC_BAD_ARGUMENT, SMDEC_BAD_STREAM,
    SMDEC_IO_ERROR, SMDEC_STARVED, SMDEC_AUDIO_ERROR, SMDEC_WORKER_ERROR,
    SMDEC_DECODE_ERROR, SMDEC_BUSY
} smdec_result;

/* Read the next bytes sequentially. Return 1 when complete, 0 while
 * pending, -1 on error. For async I/O poll advances the same request
 * and cancel must quiesce it before returning. Both may be NULL for
 * synchronous sources. The last request may be shorter than a sector. */
typedef struct {
    void *context;
    unsigned bytes;
    int (*read)(void *context, void *dest, unsigned bytes);
    int (*poll)(void *context);
    void (*cancel)(void *context);
} smdec_source;

/* Called on the master at each presentation, starting at frame zero.
 * Return nonzero to skip. Keep this short, it runs in the playback loop. */
typedef int (*smdec_callback)(void *user, unsigned frame, unsigned ticks);

/* Blocking and exclusive. See README for reserved RAM and hardware.
 * Supply exact unpadded BSV2 byte and picture counts. */
smdec_result smdec_play(const smdec_source *source, unsigned frames,
                        smdec_callback callback, void *user);

/* Optional GFS adapter. Initialize GFS before calling. */
smdec_result smdec_play_file(const char *name, unsigned frames,
                             smdec_callback callback, void *user);

#ifdef __cplusplus
}
#endif
#endif
