#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum { LIVE_IDLE, LIVE_CONNECTING, LIVE_ON } live_state_t;

void live_init(void);
live_state_t live_state(void);
void live_tap(void);  /* idle: start talking; live: cut Byte off, or end the conversation */
void live_stop(void); /* end any conversation now (mute pressed) */
void live_on_mic(const int16_t *pcm, size_t n); /* called by the mic task, 16 kHz frames */
