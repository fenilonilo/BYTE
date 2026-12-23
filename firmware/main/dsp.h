#pragma once
/* Hardware-free audio helpers: tested on the host by tools/test_dsp.c. */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Streaming 16 kHz -> 24 kHz (2:3) by linear interpolation. pos counts thirds of an input
 * sample; zero-initialise to start. */
typedef struct {
    int16_t prev;
    uint32_t pos;
} upsampler_t;

/* out must hold n * 3 / 2 + 2 samples; returns how many were written. */
size_t dsp_upsample_2_3(upsampler_t *u, const int16_t *in, size_t n, int16_t *out);

/* INMP441 words (24 bits, MSB-aligned in 32) to PCM16, shifting right by shift, saturating. */
void dsp_mic_to_pcm16(const int32_t *in, size_t n, int shift, int16_t *out);

int dsp_rms(const int16_t *s, size_t n);

/* Speech judged against the room's noise floor; zero-initialise per conversation. */
typedef struct {
    float floor; /* 0 until the first frame that is not digital silence */
    int run;     /* loud frames in a row */
} speech_t;

/* True from the third frame in a row louder than max(300, 2.5 * floor). */
bool dsp_speech(speech_t *s, const int16_t *pcm, size_t n);

/* Scale in place by permille (0..1000). */
void dsp_gain(int16_t *s, size_t n, int permille);

/* Hand pcm to push in pieces of at most `piece` bytes until *stop is set. */
void dsp_feed(const uint8_t *pcm, size_t len, size_t piece, const volatile bool *stop,
              void (*push)(const uint8_t *pcm, size_t n));

/* Byte FIFO over a caller-owned buffer; not thread-safe. */
typedef struct {
    uint8_t *buf;
    size_t cap, head, len;
} ring_t;

void ring_init(ring_t *r, uint8_t *buf, size_t cap);
size_t ring_write(ring_t *r, const uint8_t *src, size_t n); /* writes what fits */
size_t ring_read(ring_t *r, uint8_t *dst, size_t n);
void ring_clear(ring_t *r);
