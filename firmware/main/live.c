/* One spoken conversation over WS /api/v1/live, the same protocol as voice/voice/session.py.
 *
 * Threads: the websocket task only parses and forwards (it never takes s_mx, so it cannot
 * deadlock against a sender); the mic task and the live task send under s_mx; only the live
 * task opens and destroys the client. */
#include "live.h"

#include <string.h>

#include "audio.h"
#include "board.h"
#include "cJSON.h"
#include "dsp.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "net.h"
#include "view.h"

#define S(x) ((int64_t)(x) * 1000000)
#define PRE_BYTES (MIC_RATE * 2 * 5)   /* speech kept while connecting, like the panel's 5 s */
/* 1.5 s kept until someone speaks: the wake chime (never speech) and what was said over it */
#define LEAD_BYTES (MIC_RATE * 2 * 3 / 2)
#define DRAIN_FRAMES 4                 /* per mic frame: a long send would overrun the I2S DMA */
#define CONNECT_TIMEOUT S(15)
#define IDLE_CLOSE S(8)                /* after Byte's turn, nobody spoke */
#define NO_SPEECH_CLOSE S(12)          /* a tap and then silence */
#define MAX_TALK S(90)                 /* speech with no server message stops counting: a TV */
#define SPEAKING_EVERY S(2)
#define SEND_WAIT pdMS_TO_TICKS(200)

typedef enum {
    CMD_START, CMD_ANSWER, CMD_TAP, CMD_CLOSE, CMD_FINISH, CMD_READY, CMD_INTERRUPT, CMD_TURN_DONE
} cmd_t;

static const char *TAG = "live";
static QueueHandle_t s_q;
static SemaphoreHandle_t s_mx;
static esp_websocket_client_handle_t s_ws;
static volatile live_state_t s_state;
static ring_t s_pre;
static upsampler_t s_up;
static speech_t s_speech;
static volatile bool s_barged, s_idle_armed, s_heard, s_closing, s_muted;
static volatile int64_t s_started, s_live_at, s_last_activity, s_unmute_at;
static volatile int64_t s_talk_since; /* 0: no speech since the last server message */
static int64_t s_reported_at, s_asked_at;
static volatile size_t s_agent_bytes;

static void post(cmd_t c)
{
    xQueueSend(s_q, &c, 0);
}

live_state_t live_state(void)
{
    return s_state;
}

void live_tap(void)
{
    post(s_state == LIVE_IDLE || s_state == LIVE_ASKING ? CMD_START : CMD_TAP);
}

/* Caller holds s_mx. Nothing was sent, so there is no socket and the speaker is left alone. */
static void end_asking(void)
{
    if (s_state != LIVE_ASKING) return;
    ring_clear(&s_pre);
    s_state = LIVE_IDLE;
}

void live_stop_listening(void)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    end_asking();
    xSemaphoreGive(s_mx);
}

void live_set_muted(bool muted)
{
    s_muted = muted;
    if (!muted || !s_mx) return; /* not provisioned, or pressed during boot */
    live_stop_listening();
    if (s_state != LIVE_IDLE) post(CMD_CLOSE);
}

void live_listen(void)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    /* muted, no mic frame arrives: nothing could be answered */
    if (s_state == LIVE_IDLE && !s_muted && net_up()) {
        ring_clear(&s_pre);
        s_speech = (speech_t){0};
        s_heard = false;
        s_asked_at = esp_timer_get_time();
        s_unmute_at = s_asked_at + ECHO_TAIL_US; /* the speaker has only just stopped */
        s_state = LIVE_ASKING;
    }
    xSemaphoreGive(s_mx);
}

/* Caller holds s_mx. */
static void send_pcm16k(const int16_t *pcm, size_t n)
{
    static int16_t out[MIC_FRAME * 3 / 2 + 2];
    size_t k = dsp_upsample_2_3(&s_up, pcm, n, out);
    if (s_ws) esp_websocket_client_send_bin(s_ws, (const char *)out, (int)(k * 2), SEND_WAIT);
}

/* Caller holds s_mx. Oldest first. */
static void drain_pre(int frames)
{
    static int16_t frame[MIC_FRAME];
    size_t got;
    while (frames-- > 0 && (got = ring_read(&s_pre, (uint8_t *)frame, sizeof frame)) > 0)
        send_pcm16k(frame, got / 2);
}

/* Caller holds s_mx. Nothing leaves the board until someone speaks: until then only the
 * lead-in is kept. */
static void hold(const int16_t *pcm, size_t n)
{
    static int16_t oldest[MIC_FRAME];
    size_t limit = s_heard ? PRE_BYTES : LEAD_BYTES;
    while (s_pre.len + n * 2 > limit && ring_read(&s_pre, (uint8_t *)oldest, sizeof oldest) > 0) {}
    ring_write(&s_pre, (const uint8_t *)pcm, n * 2);
}

/* Caller holds s_mx. */
static void send_played(void)
{
    char msg[64];
    snprintf(msg, sizeof msg, "{\"type\":\"played\",\"audio_end_ms\":%d}", spk_clear());
    spk_mark();
    if (s_ws) esp_websocket_client_send_text(s_ws, msg, (int)strlen(msg), SEND_WAIT);
}

static void on_text(const char *data, int len)
{
    cJSON *j = cJSON_ParseWithLength(data, len);
    const char *type = cJSON_GetStringValue(cJSON_GetObjectItem(j, "type"));
    s_last_activity = esp_timer_get_time();
    s_talk_since = 0;
    if (!type) {
    } else if (!strcmp(type, "ready")) {
        post(CMD_READY);
    } else if (!strcmp(type, "interrupt")) {
        post(CMD_INTERRUPT);
    } else if (!strcmp(type, "turn_done")) {
        post(CMD_TURN_DONE);
    } else if (!strcmp(type, "transcript")) {
        const char *role = cJSON_GetStringValue(cJSON_GetObjectItem(j, "role"));
        if (role && !strcmp(role, "user")) {
            s_idle_armed = false;
            s_heard = true;
        }
    } else if (!strcmp(type, "error") || !strcmp(type, "closed")) {
        const char *code = cJSON_GetStringValue(cJSON_GetObjectItem(j, "code"));
        ESP_LOGW(TAG, "server ended the session: %s %s", type, code ? code : "");
        post(CMD_CLOSE);
    }
    cJSON_Delete(j);
}

static void on_ws(void *arg, esp_event_base_t base, int32_t id, void *event)
{
    esp_websocket_event_data_t *d = event;
    switch (id) {
    case WEBSOCKET_EVENT_CONNECTED: {
        static const char start[] = "{\"type\":\"start\",\"segment\":\"auto\"}";
        esp_websocket_client_send_text(d->client, start, sizeof start - 1, SEND_WAIT);
        break;
    }
    case WEBSOCKET_EVENT_DATA:
        if (d->op_code == 0x1) {
            /* shortcut: a text frame larger than the 4 KB buffer (a very long transcript)
             * arrives in pieces and is skipped; only type/role matter here */
            if (d->payload_offset == 0 && d->data_len == d->payload_len) on_text(d->data_ptr, d->data_len);
        } else if (d->op_code == 0x2 || d->op_code == 0x0) {
            s_last_activity = esp_timer_get_time();
            s_talk_since = 0;
            s_idle_armed = false;
            s_agent_bytes += d->data_len;
            if (s_state == LIVE_ON && !s_barged) spk_push((const uint8_t *)d->data_ptr, d->data_len, 0);
        } else if (d->op_code == 0x8) {
            /* 4000: another client took the session. Never reconnect on our own (spec). */
            ESP_LOGI(TAG, "closed by server: %d", d->close_status_code);
        }
        break;
    case WEBSOCKET_EVENT_DISCONNECTED:
    case WEBSOCKET_EVENT_CLOSED:
    case WEBSOCKET_EVENT_ERROR:
        post(CMD_FINISH);
        break;
    default:
        break;
    }
}

static void finish(void)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    esp_websocket_client_handle_t ws = s_ws;
    s_ws = NULL;
    s_state = LIVE_IDLE;
    xSemaphoreGive(s_mx);
    if (ws) esp_websocket_client_destroy(ws);
    spk_clear();
    if (s_closing || ws) ESP_LOGI(TAG, "session over, %u bytes of speech heard", (unsigned)s_agent_bytes);
    s_closing = false;
}

/* A tap starts fresh, with the chime; an answer keeps what was already heard. */
static void open_session(bool answering)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    bool wanted = s_state == LIVE_ASKING || (!answering && s_state == LIVE_IDLE);
    if (!wanted || !net_up()) {
        end_asking();
        xSemaphoreGive(s_mx);
        return;
    }
    if (!answering) {
        ring_clear(&s_pre);
        s_heard = false;
        s_speech = (speech_t){0};
    }
    s_up = (upsampler_t){0};
    s_barged = s_idle_armed = s_closing = false;
    s_agent_bytes = 0;
    s_talk_since = s_reported_at = 0;
    s_started = s_last_activity = esp_timer_get_time();
    s_state = LIVE_CONNECTING;
    xSemaphoreGive(s_mx);
    if (!answering) spk_tone(TONE_WAKE);
    esp_websocket_client_handle_t ws = net_ws("/api/v1/live", on_ws);
    xSemaphoreTake(s_mx, portMAX_DELAY);
    s_ws = ws;
    xSemaphoreGive(s_mx);
    if (!ws) {
        ESP_LOGW(TAG, "could not reach the server");
        finish();
    }
}

static void go_live(void)
{
    xSemaphoreTake(s_mx, portMAX_DELAY);
    /* the state flips only after the drain, so frames arriving meanwhile stay in order */
    if (s_heard) drain_pre(PRE_BYTES);
    s_state = LIVE_ON;
    s_live_at = s_last_activity = esp_timer_get_time();
    spk_mark();
    xSemaphoreGive(s_mx);
    ESP_LOGI(TAG, "live after %d ms", (int)((s_live_at - s_started) / 1000));
}

static void live_task(void *arg)
{
    cmd_t c;
    for (;;) {
        if (!xQueueReceive(s_q, &c, pdMS_TO_TICKS(100))) {
            /* timed here, not by mic frames: the wait must end even if none arrive */
            xSemaphoreTake(s_mx, portMAX_DELAY);
            if (s_state == LIVE_ASKING && !s_heard && answer_over(s_asked_at, esp_timer_get_time())) {
                ESP_LOGI(TAG, "question unanswered");
                end_asking();
            }
            xSemaphoreGive(s_mx);
            continue;
        }
        switch (c) {
        case CMD_START:
            open_session(false);
            break;
        case CMD_ANSWER:
            open_session(true);
            break;
        case CMD_READY:
            if (s_state == LIVE_CONNECTING) go_live();
            break;
        case CMD_TAP: /* while Byte talks a tap cuts it off; otherwise it ends the talk */
            if (s_state == LIVE_ON && spk_busy()) {
                xSemaphoreTake(s_mx, portMAX_DELAY);
                s_barged = true;
                s_idle_armed = false;
                send_played();
                xSemaphoreGive(s_mx);
                spk_tone(TONE_WAKE);
                break;
            }
            /* fall through */
        case CMD_CLOSE:
            if (s_ws && !s_closing) {
                s_closing = true;
                esp_websocket_client_close(s_ws, pdMS_TO_TICKS(1000));
            }
            finish();
            break;
        case CMD_FINISH:
            finish();
            break;
        case CMD_INTERRUPT: /* the owner spoke over Byte: report how much was really heard */
            if (s_state != LIVE_ON) break;
            xSemaphoreTake(s_mx, portMAX_DELAY);
            s_barged = false;
            send_played();
            xSemaphoreGive(s_mx);
            break;
        case CMD_TURN_DONE:
            s_barged = false;
            s_idle_armed = true;
            s_last_activity = esp_timer_get_time();
            spk_mark();
            break;
        }
    }
}

static bool mic_deaf(int64_t now)
{
    /* Half-duplex: no echo cancellation yet, so the mic is ignored while Byte talks.
     * shortcut: tap to cut Byte off; ESP-SR AEC would allow plain talk-over. */
    if (spk_busy()) {
        s_unmute_at = now + ECHO_TAIL_US;
        s_last_activity = now;
        return true;
    }
    return now < s_unmute_at;
}

/* Caller holds s_mx. The echo tail is Byte's own voice: it sets the noise floor, never held. */
static void await_answer(const int16_t *pcm, size_t n, bool deaf)
{
    bool loud = dsp_speech(&s_speech, pcm, n);
    if (deaf) {
        s_speech.run = 0;
        return;
    }
    hold(pcm, n);
    if (loud && !s_heard) {
        s_heard = true;
        post(CMD_ANSWER);
    }
}

void live_on_mic(const int16_t *pcm, size_t n)
{
    if (s_state == LIVE_IDLE) return;
    int64_t now = esp_timer_get_time();
    xSemaphoreTake(s_mx, portMAX_DELAY);
    bool deaf = mic_deaf(now);
    if (s_state == LIVE_ASKING) {
        await_answer(pcm, n, deaf);
        xSemaphoreGive(s_mx);
        return;
    }
    /* before Byte's first audio the speaker only plays the wake chime: held, and it sets the
     * noise floor (the owner may be talking right after it), but never counts as speech */
    bool chime = deaf && !s_heard && s_agent_bytes == 0;
    bool speaking = (!deaf || chime) && dsp_speech(&s_speech, pcm, n) && !deaf;
    if (deaf) s_speech.run = 0;
    if (speaking) s_heard = true;
    bool keep = !deaf || chime;
    if (s_state == LIVE_CONNECTING) {
        if (now - s_started > CONNECT_TIMEOUT) post(CMD_CLOSE);
        else if (keep) hold(pcm, n);
    } else if (s_state == LIVE_ON) {
        if (speaking) {
            if (!s_talk_since) s_talk_since = now;
            if (now - s_talk_since <= MAX_TALK) s_last_activity = now;
        }
        bool silent_start = !s_heard && s_agent_bytes == 0 && now - s_live_at > NO_SPEECH_CLOSE;
        bool idle = s_idle_armed && now - s_last_activity > IDLE_CLOSE;
        if (!deaf && (silent_start || idle)) {
            s_idle_armed = false;
            s_live_at = now; /* post once, not every frame until the close lands */
            post(CMD_CLOSE);
        } else {
            if (keep) hold(pcm, n);
            if (s_heard) drain_pre(DRAIN_FRAMES);
            if (speaking && now - s_reported_at >= SPEAKING_EVERY) {
                static const char msg[] = "{\"type\":\"speaking\"}";
                s_reported_at = now;
                if (s_ws) esp_websocket_client_send_text(s_ws, msg, sizeof msg - 1, SEND_WAIT);
            }
        }
    }
    xSemaphoreGive(s_mx);
}

void live_init(void)
{
    s_q = xQueueCreate(16, sizeof(cmd_t));
    s_mx = xSemaphoreCreateMutex();
    uint8_t *mem = heap_caps_malloc(PRE_BYTES, MALLOC_CAP_SPIRAM);
    ESP_ERROR_CHECK(mem ? ESP_OK : ESP_ERR_NO_MEM);
    ring_init(&s_pre, mem, PRE_BYTES);
    xTaskCreatePinnedToCore(live_task, "live", 6144, NULL, 5, NULL, 0);
}
