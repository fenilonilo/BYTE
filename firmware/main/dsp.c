#include "dsp.h"

#include <math.h>
#include <string.h>

size_t dsp_upsample_2_3(upsampler_t *u, const int16_t *in, size_t n, int16_t *out)
{
    /* Input viewed as [prev, in[0], ..., in[n-1]]; output k sits at pos = 2k thirds.
     * shortcut: linear interpolation aliases a little above 5 kHz; fine for speech recognition,
     * swap for a polyphase FIR if transcripts suffer. */
    size_t k = 0;
    while (u->pos / 3 + 1 <= n) {
        size_t i = u->pos / 3;
        int32_t f = (int32_t)(u->pos % 3);
        int32_t a = i ? in[i - 1] : u->prev;
        int32_t b = in[i];
        out[k++] = (int16_t)(a + (b - a) * f / 3);
        u->pos += 2;
    }
    if (n) {
        u->pos -= (uint32_t)(3 * n);
        u->prev = in[n - 1];
    }
    return k;
}

void dsp_mic_to_pcm16(const int32_t *in, size_t n, int shift, int16_t *out)
{
    for (size_t i = 0; i < n; i++) {
        int32_t v = in[i] >> shift;
        out[i] = (int16_t)(v > 32767 ? 32767 : v < -32768 ? -32768 : v);
    }
}

int dsp_rms(const int16_t *s, size_t n)
{
    if (!n) return 0;
    uint64_t acc = 0;
    for (size_t i = 0; i < n; i++) acc += (uint64_t)((int32_t)s[i] * s[i]);
    return (int)sqrt((double)acc / (double)n);
}

bool dsp_speech(speech_t *s, const int16_t *pcm, size_t n)
{
    float level = (float)dsp_rms(pcm, n);
    /* the floor starts at the lowest level seen, so talking at once is heard after the first dip */
    if (s->floor == 0 || level < s->floor) s->floor = level;
    float over = 2.5f * s->floor;
    if (level > (over > 300 ? over : 300)) return ++s->run >= 3;
    s->run = 0;
    float risen = s->floor * 1.02f;
    s->floor = level < risen ? level : risen;
    return false;
}

void dsp_gain(int16_t *s, size_t n, int permille)
{
    for (size_t i = 0; i < n; i++) s[i] = (int16_t)((int32_t)s[i] * permille / 1000);
}

void dsp_feed(const uint8_t *pcm, size_t len, size_t piece, const volatile bool *stop,
              void (*push)(const uint8_t *pcm, size_t n))
{
    for (size_t at = 0; at < len && !*stop; at += piece)
        push(pcm + at, len - at < piece ? len - at : piece);
}

void ring_init(ring_t *r, uint8_t *buf, size_t cap)
{
    r->buf = buf;
    r->cap = cap;
    r->head = r->len = 0;
}

size_t ring_write(ring_t *r, const uint8_t *src, size_t n)
{
    if (n > r->cap - r->len) n = r->cap - r->len;
    size_t tail = (r->head + r->len) % r->cap;
    size_t first = n < r->cap - tail ? n : r->cap - tail;
    memcpy(r->buf + tail, src, first);
    memcpy(r->buf, src + first, n - first);
    r->len += n;
    return n;
}

size_t ring_read(ring_t *r, uint8_t *dst, size_t n)
{
    if (n > r->len) n = r->len;
    size_t first = n < r->cap - r->head ? n : r->cap - r->head;
    memcpy(dst, r->buf + r->head, first);
    memcpy(dst + first, r->buf, n - first);
    r->head = (r->head + n) % r->cap;
    r->len -= n;
    return n;
}

void ring_clear(ring_t *r)
{
    r->head = r->len = 0;
}
