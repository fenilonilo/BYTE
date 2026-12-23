/* Host test for main/dsp.c: cc -I../main ../main/dsp.c test_dsp.c -lm && ./a.out */
#include <assert.h>
#include <stdio.h>
#include <string.h>

#include "dsp.h"

static void test_upsample_counts_and_constant(void)
{
    int16_t in[640], out[640 * 3 / 2 + 2];
    for (int i = 0; i < 640; i++) in[i] = 1000;
    upsampler_t u = {0};
    for (int chunk = 0; chunk < 3; chunk++) {
        size_t k = dsp_upsample_2_3(&u, in, 640, out);
        assert(k == 960); /* 40 ms at 16 kHz -> 40 ms at 24 kHz, every chunk */
        for (size_t j = chunk ? 0 : 2; j < k; j++) assert(out[j] == 1000);
    }
}

static void test_upsample_is_seamless_across_chunks(void)
{
    int16_t in[300], whole[460], a[460], b[460];
    for (int i = 0; i < 300; i++) in[i] = (int16_t)(i * 90 - 13000);
    upsampler_t u1 = {0}, u2 = {0};
    size_t nw = dsp_upsample_2_3(&u1, in, 300, whole);
    size_t na = dsp_upsample_2_3(&u2, in, 117, a);
    size_t nb = dsp_upsample_2_3(&u2, in + 117, 183, b);
    assert(na + nb == nw);
    assert(memcmp(whole, a, na * 2) == 0);
    assert(memcmp(whole + na, b, nb * 2) == 0);
    assert(whole[3] == in[1]);                       /* pos 6 thirds: exactly in[1] */
    assert(whole[4] == in[1] + (in[2] - in[1]) * 2 / 3); /* pos 8: two thirds of the way */
}

static void test_mic_saturates(void)
{
    int32_t in[3] = {0x7fffff00, -0x7fffff00, 0x00040000};
    int16_t out[3];
    dsp_mic_to_pcm16(in, 3, 12, out);
    assert(out[0] == 32767 && out[1] == -32768 && out[2] == 64);
}

static void test_ring_wraps(void)
{
    uint8_t mem[8], got[8];
    ring_t r;
    ring_init(&r, mem, sizeof mem);
    assert(ring_write(&r, (const uint8_t *)"abcdef", 6) == 6);
    assert(ring_read(&r, got, 4) == 4 && memcmp(got, "abcd", 4) == 0);
    assert(ring_write(&r, (const uint8_t *)"ghijklmn", 8) == 6); /* only 6 free */
    assert(ring_read(&r, got, 8) == 8 && memcmp(got, "efghijkl", 8) == 0);
    ring_clear(&r);
    assert(r.len == 0);
}

static void test_rms_and_gain(void)
{
    int16_t s[4] = {1000, -1000, 1000, -1000};
    assert(dsp_rms(s, 4) == 1000);
    dsp_gain(s, 4, 500);
    assert(s[0] == 500 && s[1] == -500);
}

/* One 40 ms frame whose RMS is exactly `level`. */
static bool hear(speech_t *s, int level)
{
    int16_t pcm[640];
    for (int i = 0; i < 640; i++) pcm[i] = (int16_t)(i % 2 ? -level : level);
    return dsp_speech(s, pcm, 640);
}

/* Feeds n frames; true if any of them counted as speech. */
static bool hear_n(speech_t *s, int level, int n)
{
    bool heard = false;
    while (n--) heard |= hear(s, level);
    return heard;
}

static void test_speech_ignores_steady_noise(void)
{
    speech_t s = {0};
    assert(!hear_n(&s, 500, 250));
}

static void test_speech_over_the_floor(void)
{
    speech_t s = {0};
    hear_n(&s, 500, 50);
    assert(!hear(&s, 2000));
    assert(!hear(&s, 2000));
    assert(hear(&s, 2000));
}

static void test_speech_needs_three_frames_in_a_row(void)
{
    speech_t s = {0};
    hear_n(&s, 500, 50);
    assert(!hear_n(&s, 2000, 2));
    assert(!hear(&s, 500));
    assert(!hear_n(&s, 2000, 2));
}

static void test_speech_minimum_level(void)
{
    speech_t s = {0};
    hear_n(&s, 0, 10); /* a silent start must not leave the floor stuck at zero */
    hear_n(&s, 10, 10);
    assert(!hear_n(&s, 300, 10));
    assert(hear_n(&s, 301, 3));
}

static void test_speech_floor_recovers_after_a_loud_minute(void)
{
    speech_t s = {0};
    hear_n(&s, 500, 50);
    assert(!hear_n(&s, 1200, 1500)); /* louder room, under the threshold: the floor climbs */
    assert(!hear_n(&s, 2500, 3));
    hear(&s, 500);
    assert(hear_n(&s, 2000, 3));
    assert(hear_n(&s, 5000, 1500)); /* a minute of speech does not raise the floor */
    hear(&s, 500);
    assert(hear_n(&s, 2000, 3));
}

static void test_speech_from_the_first_frame(void)
{
    speech_t s = {0};
    bool heard = false;
    const int talk[] = {3000, 3000, 600, 3000, 3000, 3000}; /* a dip between syllables */
    for (size_t i = 0; i < sizeof talk / sizeof *talk; i++) heard |= hear(&s, talk[i]);
    assert(heard);
}

/* live.c scores the chime for the floor only, so talk that follows it needs no dip. */
static void test_speech_right_after_the_chime(void)
{
    speech_t s = {0};
    hear_n(&s, 8000, 5);
    s.run = 0;
    hear_n(&s, 500, 3);
    s.run = 0;
    assert(hear_n(&s, 2000, 3));
}

static uint8_t fed[64];
static size_t fed_len, fed_pieces, stop_after;
static volatile bool fed_stop;

static void record(const uint8_t *pcm, size_t n)
{
    memcpy(fed + fed_len, pcm, n);
    fed_len += n;
    if (++fed_pieces == stop_after) fed_stop = true;
}

static void feed(size_t len, size_t stop_at)
{
    static const uint8_t pcm[] = "abcdefghij";
    fed_len = fed_pieces = 0;
    fed_stop = false;
    stop_after = stop_at;
    dsp_feed(pcm, len, 4, &fed_stop, record);
}

static void test_feed_stops_between_pieces(void)
{
    feed(10, 0);
    assert(fed_pieces == 3 && fed_len == 10 && memcmp(fed, "abcdefghij", 10) == 0);
    feed(10, 1); /* stopped while the first piece was going in: nothing more follows */
    assert(fed_pieces == 1 && fed_len == 4);
    feed(0, 0);
    assert(fed_pieces == 0);
    fed_stop = true;
    fed_pieces = 0;
    dsp_feed((const uint8_t *)"ab", 2, 4, &fed_stop, record);
    assert(fed_pieces == 0);
}

int main(void)
{
    test_feed_stops_between_pieces();
    test_speech_right_after_the_chime();
    test_speech_ignores_steady_noise();
    test_speech_over_the_floor();
    test_speech_needs_three_frames_in_a_row();
    test_speech_minimum_level();
    test_speech_floor_recovers_after_a_loud_minute();
    test_speech_from_the_first_frame();
    test_upsample_counts_and_constant();
    test_upsample_is_seamless_across_chunks();
    test_mic_saturates();
    test_ring_wraps();
    test_rms_and_gain();
    puts("dsp ok");
    return 0;
}
