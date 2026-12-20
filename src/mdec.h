#ifndef SMDEC_MDEC_H
#define SMDEC_MDEC_H
#include <stdint.h>
int smdec_present(int wait);
int smdec_service(void);
int smdec_start(void);
int smdec_finish(void);
void smdec_begin(volatile uint32_t *page,const uint32_t *packet);
void smdec_stop(void);
#endif
