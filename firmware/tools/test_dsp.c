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

int main(void)
{
    test_upsample_counts_and_constant();
    test_upsample_is_seamless_across_chunks();
    test_mic_saturates();
    test_ring_wraps();
    test_rms_and_gain();
    puts("dsp ok");
    return 0;
}
