#ifndef SMDEC_MOVIE_AUDIO_H
#define SMDEC_MOVIE_AUDIO_H

/* Each audio page contains 90 stereo XA records of 28 sample pairs. */
enum { MOVIE_AUDIO_BYTES=90*30, MOVIE_AUDIO_FRAMES=16, MOVIE_TICKS=44100/15 };

int smdec_audio_init(void);
int smdec_audio_write(unsigned frame, const unsigned short *xa);
int smdec_audio_start(unsigned frames);
unsigned smdec_audio_ticks(void);
unsigned smdec_audio_status(void);
void smdec_audio_stop(void);

#endif
