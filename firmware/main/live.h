#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

typedef enum { LIVE_IDLE, LIVE_CONNECTING, LIVE_ON, LIVE_ASKING } live_state_t;

void live_init(void);
live_state_t live_state(void);
void live_tap(void);  /* idle: start talking; live: cut Byte off, or end the conversation */
void live_set_muted(bool muted); /* muting ends any conversation or wait for an answer */
void live_listen(void);          /* Byte asked: take an answer for a few seconds, no tap */
void live_stop_listening(void);  /* give up that wait (an alarm is about to ring) */
void live_on_mic(const int16_t *pcm, size_t n); /* called by the mic task, 16 kHz frames */
