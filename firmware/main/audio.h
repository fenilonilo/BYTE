#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "freertos/FreeRTOS.h"

typedef enum { TONE_WAKE, TONE_CHIME, TONE_BEEPS, TONE_COUNT } tone_t;

/* Starts the mic (16 kHz, delivered to on_mic in 40 ms frames) and the speaker (24 kHz). */
void audio_init(void (*on_mic)(const int16_t *pcm, size_t n));

/* Queue PCM16 mono 24 kHz; waits up to `wait` for room. Returns the bytes queued. */
size_t spk_push(const uint8_t *pcm, size_t bytes, TickType_t wait);
void spk_tone(tone_t tone);
bool spk_busy(void);         /* audio queued or still leaving the DMA */
int spk_clear(void);         /* drop queued audio; ms of the current response already played */
void spk_mark(void);         /* a new response starts: restart the played-ms count */
int spk_level(void);         /* 0..100, loudness of what is playing now (for the mouth) */
void spk_set_volume(int v);  /* 0..100 */
