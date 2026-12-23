#include "audio.h"

#include <math.h>

#include "board.h"
#include "driver/i2s_std.h"
#include "dsp.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/semphr.h"
#include "freertos/task.h"

/* INMP441 is quiet: >>12 keeps 4 bits of headroom over a 16-bit word (+24 dB) */
#define MIC_SHIFT 12
#define SPK_RING_BYTES (SPK_RATE * 2 * 10) /* 10 s */
#define SPK_CHUNK 480                      /* 20 ms */
/* the 3 W speaker on a 3.2 W amplifier: full scale stays a little under its rating */
#define SPK_MAX_PERMILLE 850
#define DMA_TAIL_US 150000

static const char *TAG = "audio";
static i2s_chan_handle_t s_rx, s_tx;
static void (*s_on_mic)(const int16_t *, size_t);
static SemaphoreHandle_t s_mx;
static ring_t s_ring;
static volatile int64_t s_last_write;
static volatile uint32_t s_played; /* samples since spk_mark */
static volatile int s_level, s_volume = 70;
static int16_t *s_tone[TONE_COUNT];
static size_t s_tone_len[TONE_COUNT];

static size_t tone_into(int16_t *dst, float freq, float seconds)
{
    size_t n = (size_t)(SPK_RATE * seconds);
    for (size_t i = 0; dst && i < n; i++)
        dst[i] = freq > 0 ? (int16_t)(sinf(2 * (float)M_PI * freq * i / SPK_RATE) * 0.3f * 32767) : 0;
    return n;
}

/* Same sounds as voice/voice/notifications.py, so every Byte body sounds alike. */
static void make_tones(void)
{
    static const float spec[TONE_COUNT][8][2] = {
        [TONE_WAKE] = {{880, .08f}, {1320, .1f}},
        [TONE_CHIME] = {{660, .15f}, {880, .2f}, {0, .2f}},
        [TONE_BEEPS] = {{880, .2f}, {0, .1f}, {880, .2f}, {0, .1f}, {880, .2f}, {0, .1f}, {0, .3f}},
    };
    for (int t = 0; t < TONE_COUNT; t++) {
        for (int pass = 0; pass < 2; pass++) {
            size_t n = 0;
            for (int p = 0; p < 8 && spec[t][p][1] > 0; p++)
                n += tone_into(pass ? s_tone[t] + n : NULL, spec[t][p][0], spec[t][p][1]);
            if (!pass) s_tone[t] = heap_caps_malloc(n * 2, MALLOC_CAP_SPIRAM);
            s_tone_len[t] = n * 2;
        }
    }
}

static void mic_task(void *arg)
{
    static int32_t raw[MIC_FRAME];
    static int16_t pcm[MIC_FRAME];
    for (;;) {
        size_t got = 0;
        if (i2s_channel_read(s_rx, raw, sizeof raw, &got, portMAX_DELAY) != ESP_OK) continue;
        dsp_mic_to_pcm16(raw, got / 4, MIC_SHIFT, pcm);
        s_on_mic(pcm, got / 4);
    }
}

static void spk_task(void *arg)
{
    static int16_t buf[SPK_CHUNK];
    for (;;) {
        xSemaphoreTake(s_mx, portMAX_DELAY);
        size_t n = ring_read(&s_ring, (uint8_t *)buf, sizeof buf);
        xSemaphoreGive(s_mx);
        if (!n) {
            s_level = 0;
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        size_t samples = n / 2, wrote = 0;
        s_level = dsp_rms(buf, samples) * 100 / 6000;
        if (s_level > 100) s_level = 100;
        dsp_gain(buf, samples, s_volume * SPK_MAX_PERMILLE / 100);
        i2s_channel_write(s_tx, buf, samples * 2, &wrote, portMAX_DELAY);
        s_played += samples;
        s_last_write = esp_timer_get_time();
    }
}

static void init_i2s(void)
{
    i2s_chan_config_t rx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_0, I2S_ROLE_MASTER);
    ESP_ERROR_CHECK(i2s_new_channel(&rx_cfg, NULL, &s_rx));
    i2s_std_config_t rx = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(MIC_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_32BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {.mclk = I2S_GPIO_UNUSED, .bclk = PIN_MIC_SCK, .ws = PIN_MIC_WS,
                     .dout = I2S_GPIO_UNUSED, .din = PIN_MIC_SD},
    };
    rx.slot_cfg.slot_mask = I2S_STD_SLOT_LEFT; /* L/R tied to GND */
    ESP_ERROR_CHECK(i2s_channel_init_std_mode(s_rx, &rx));
    ESP_ERROR_CHECK(i2s_channel_enable(s_rx));

    i2s_chan_config_t tx_cfg = I2S_CHANNEL_DEFAULT_CONFIG(I2S_NUM_1, I2S_ROLE_MASTER);
    tx_cfg.auto_clear = true; /* silence, not the last buffer looping, when nothing is queued */
    ESP_ERROR_CHECK(i2s_new_channel(&tx_cfg, &s_tx, NULL));
    i2s_std_config_t tx = {
        .clk_cfg = I2S_STD_CLK_DEFAULT_CONFIG(SPK_RATE),
        .slot_cfg = I2S_STD_PHILIPS_SLOT_DEFAULT_CONFIG(I2S_DATA_BIT_WIDTH_16BIT, I2S_SLOT_MODE_MONO),
        .gpio_cfg = {.mclk = I2S_GPIO_UNUSED, .bclk = PIN_AMP_BCLK, .ws = PIN_AMP_LRC,
                     .dout = PIN_AMP_DIN, .din = I2S_GPIO_UNUSED},
    };
    /* the MAX98357A plays (L+R)/2 with SD floating: send the sample on both slots */
    tx.slot_cfg.slot_mask = I2S_STD_SLOT_BOTH;
    ESP_ERROR_CHECK(i2s_channel_init_std_mode(s_tx, &tx));
    ESP_ERROR_CHECK(i2s_channel_enable(s_tx));
}

void audio_init(void (*on_mic)(const int16_t *pcm, size_t n))
{
    s_on_mic = on_mic;
    s_mx = xSemaphoreCreateMutex();
    uint8_t *mem = heap_caps_malloc(SPK_RING_BYTES, MALLOC_CAP_SPIRAM);
    ESP_ERROR_CHECK(mem ? ESP_OK : ESP_ERR_NO_MEM);
    ring_init(&s_ring, mem, SPK_RING_BYTES);
    make_tones();
    init_i2s();
    xTaskCreatePinnedToCore(spk_task, "spk", 4096, NULL, 7, NULL, 1);
    xTaskCreatePinnedToCore(mic_task, "mic", 8192, NULL, 6, NULL, 1);
    ESP_LOGI(TAG, "audio up");
}

size_t spk_push(const uint8_t *pcm, size_t bytes, TickType_t wait)
{
    size_t done = 0;
    TickType_t start = xTaskGetTickCount();
    for (;;) {
        xSemaphoreTake(s_mx, portMAX_DELAY);
        done += ring_write(&s_ring, pcm + done, bytes - done);
        xSemaphoreGive(s_mx);
        if (done >= bytes || xTaskGetTickCount() - start >= wait) return done;
        vTaskDelay(pdMS_TO_TICKS(20));
    }
}

void spk_tone(tone_t tone)
{
    spk_push((const uint8_t *)s_tone[tone], s_tone_len[tone], pdMS_TO_TICKS(1000));
}

bool spk_busy(void)
{
    return s_ring.len > 0 || esp_timer_get_time() - s_last_write < DMA_TAIL_US;
}

int spk_clear(void)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    ring_clear(&s_ring);
    int ms = (int)(s_played / (SPK_RATE / 1000));
    xSemaphoreGive(s_mx);
    return ms;
}

void spk_mark(void)
{
    s_played = 0;
}

int spk_level(void)
{
    return spk_busy() ? s_level : 0;
}

void spk_set_volume(int v)
{
    s_volume = v < 0 ? 0 : v > 100 ? 100 : v;
}
