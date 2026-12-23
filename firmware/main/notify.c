/* Always-open link to WS /ws/notifications: Byte speaks first (voice/voice/notifications.py).
 * A reminder is a JSON header then one binary PCM frame; it plays once, an alarm rings until a
 * tap (or 5 minutes), and only then is it acked. A reminder whose ack was lost comes back on the
 * next connection and is acked without playing twice. */
#include "notify.h"

#include <string.h>

#include "audio.h"
#include "cJSON.h"
#include "config.h"
#include "dsp.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "live.h"
#include "net.h"

#define RETRY_MS 5000
#define MAX_SPEECH_BYTES (24000 * 2 * 60) /* one minute of speech */
#define PIECE_BYTES (24000 * 2 / 10) /* 100 ms of speech */
#define RING_PAUSE_MS 4000
#define RING_LIMIT_US (5LL * 60 * 1000000)
#define SPEAK_EVERY 4 /* rings per spoken message */
#define DOWN BIT0

typedef struct {
    char id[64];
    bool alarm, ask;
    uint8_t *pcm;
    size_t len;
} reminder_t;

static const char *TAG = "notify";
static QueueHandle_t s_q;
static SemaphoreHandle_t s_mx; /* guards s_ws against destroy while the player acks */
static EventGroupHandle_t s_eg;
static esp_websocket_client_handle_t s_ws;
static volatile bool s_linked, s_evicted, s_ringing, s_stop;
static reminder_t s_pending; /* header seen, audio arriving (websocket task only) */
static status_t s_status;    /* written by the websocket task, read by the screen's */
static int64_t s_clock;      /* clock_offset(), guarded with the status */
static portMUX_TYPE s_status_mux = portMUX_INITIALIZER_UNLOCKED;

bool notify_linked(void)
{
    return s_linked;
}

bool notify_ringing(void)
{
    return s_ringing && !s_stop;
}

bool notify_stop(void)
{
    if (!notify_ringing()) return false;
    s_stop = true;
    spk_clear();
    return true;
}

status_t notify_status(void)
{
    taskENTER_CRITICAL(&s_status_mux);
    status_t s = s_status;
    taskEXIT_CRITICAL(&s_status_mux);
    return s;
}

static int64_t uptime_s(void)
{
    return esp_timer_get_time() / 1000000;
}

int64_t notify_now(void)
{
    taskENTER_CRITICAL(&s_status_mux);
    int64_t offset = s_clock;
    taskEXIT_CRITICAL(&s_status_mux);
    return offset ? offset + uptime_s() : 0;
}

static const char *field(const cJSON *j, const char *name)
{
    return cJSON_GetStringValue(cJSON_GetObjectItem(j, name));
}

static void send_volume(esp_websocket_client_handle_t c)
{
    char msg[48];
    snprintf(msg, sizeof msg, "{\"type\":\"volume\",\"level\":%d}", g_cfg.volume);
    esp_websocket_client_send_text(c, msg, (int)strlen(msg), pdMS_TO_TICKS(500));
}

static void on_text(esp_websocket_client_handle_t c, const char *data, int len)
{
    cJSON *j = cJSON_ParseWithLength(data, len);
    const char *type = cJSON_GetStringValue(cJSON_GetObjectItem(j, "type"));
    if (type && !strcmp(type, "volume")) {
        cJSON *lv = cJSON_GetObjectItem(j, "level");
        if (cJSON_IsNumber(lv) && lv->valueint >= 0 && lv->valueint <= 100) {
            config_save_volume(lv->valueint);
            spk_set_volume(lv->valueint);
        }
        send_volume(c); /* report what the speaker holds now */
    } else if (type && !strcmp(type, "status")) {
        status_t s = status_parse(field(j, "mood"), field(j, "focus_until"), field(j, "attention"));
        int64_t clock = clock_offset(s_clock, field(j, "now"), uptime_s()); /* only writer */
        taskENTER_CRITICAL(&s_status_mux);
        s_status = s;
        s_clock = clock;
        taskEXIT_CRITICAL(&s_status_mux);
    } else if (type && !strcmp(type, "reminder")) {
        cJSON *id = cJSON_GetObjectItem(j, "id");
        const char *kind = cJSON_GetStringValue(cJSON_GetObjectItem(j, "kind"));
        free(s_pending.pcm);
        s_pending = (reminder_t){.alarm = kind && !strcmp(kind, "alarme"),
                                 .ask = cJSON_IsTrue(cJSON_GetObjectItem(j, "ask"))};
        if (cJSON_IsString(id)) strlcpy(s_pending.id, id->valuestring, sizeof s_pending.id);
        else if (cJSON_IsNumber(id)) snprintf(s_pending.id, sizeof s_pending.id, "%d", id->valueint);
    }
    cJSON_Delete(j);
}

static void on_audio(const esp_websocket_event_data_t *d)
{
    if (!s_pending.id[0] || d->payload_len > MAX_SPEECH_BYTES) return;
    if (d->payload_offset == 0) {
        free(s_pending.pcm);
        s_pending.pcm = heap_caps_malloc(d->payload_len ? d->payload_len : 1, MALLOC_CAP_SPIRAM);
        s_pending.len = 0;
    }
    if (!s_pending.pcm || d->payload_offset + d->data_len > d->payload_len) return;
    memcpy(s_pending.pcm + d->payload_offset, d->data_ptr, d->data_len);
    s_pending.len = d->payload_offset + d->data_len;
    if (s_pending.len == (size_t)d->payload_len) { /* whole frame in: hand it to the player */
        if (xQueueSend(s_q, &s_pending, 0) != pdTRUE) free(s_pending.pcm);
        s_pending = (reminder_t){0};
    }
}

static void on_ws(void *arg, esp_event_base_t base, int32_t id, void *event)
{
    esp_websocket_event_data_t *d = event;
    switch (id) {
    case WEBSOCKET_EVENT_CONNECTED:
        s_linked = true;
        ESP_LOGI(TAG, "linked");
        send_volume(d->client);
        break;
    case WEBSOCKET_EVENT_DATA:
        if (d->op_code == 0x1 && d->payload_offset == 0 && d->data_len == d->payload_len)
            on_text(d->client, d->data_ptr, d->data_len);
        else if (d->op_code == 0x2 || d->op_code == 0x0)
            on_audio(d);
        else if (d->op_code == 0x8 && d->close_status_code == 4000)
            s_evicted = true; /* another listener took over: never fight it for the link */
        break;
    case WEBSOCKET_EVENT_DISCONNECTED:
    case WEBSOCKET_EVENT_CLOSED:
    case WEBSOCKET_EVENT_ERROR:
        s_linked = false;
        xEventGroupSetBits(s_eg, DOWN);
        break;
    default:
        break;
    }
}

static void link_task(void *arg)
{
    for (;;) {
        if (!net_up() || s_evicted || net_auth_failed()) {
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }
        xEventGroupClearBits(s_eg, DOWN);
        esp_websocket_client_handle_t ws = net_ws("/api/v1/ws/notifications", on_ws);
        if (ws) {
            xSemaphoreTake(s_mx, portMAX_DELAY);
            s_ws = ws;
            xSemaphoreGive(s_mx);
            xEventGroupWaitBits(s_eg, DOWN, pdTRUE, pdTRUE, portMAX_DELAY);
            xSemaphoreTake(s_mx, portMAX_DELAY);
            s_ws = NULL;
            xSemaphoreGive(s_mx);
            esp_websocket_client_destroy(ws);
        }
        if (s_evicted) ESP_LOGW(TAG, "another device took the reminders link; restart to take it back");
        vTaskDelay(pdMS_TO_TICKS(RETRY_MS));
    }
}

static void drain(void)
{
    while (spk_busy() && !s_stop) vTaskDelay(pdMS_TO_TICKS(100));
}

static void push_piece(const uint8_t *pcm, size_t n)
{
    spk_push(pcm, n, portMAX_DELAY);
}

/* In pieces, so a tap stops a speech longer than the speaker's ring; the clear drops the piece
 * that was going in while the tap cleared the ring. */
static void speak(const reminder_t *r)
{
    dsp_feed(r->pcm, r->len, PIECE_BYTES, &s_stop, push_piece);
    if (s_stop) spk_clear();
}

static void play(const reminder_t *r)
{
    if (r->alarm) live_stop_listening(); /* an alarm does not wait for an answer */
    while (live_state() != LIVE_IDLE) vTaskDelay(pdMS_TO_TICKS(100)); /* never over a talk */
    s_stop = false;
    s_ringing = true;
    if (!r->alarm) {
        spk_tone(TONE_CHIME);
        speak(r);
        drain();
    } else {
        int64_t until = esp_timer_get_time() + RING_LIMIT_US;
        for (int ring = 0; !s_stop && esp_timer_get_time() < until; ring++) {
            spk_tone(TONE_BEEPS);
            if (ring % SPEAK_EVERY == 0) speak(r);
            drain();
            for (int t = 0; t < RING_PAUSE_MS / 100 && !s_stop; t++) vTaskDelay(pdMS_TO_TICKS(100));
        }
        ESP_LOGI(TAG, "alarm done, stopped=%d", s_stop);
    }
    s_ringing = false;
}

static void player_task(void *arg)
{
    static char done[64]; /* last id played: not played again if its ack was lost */
    reminder_t r;
    for (;;) {
        xQueueReceive(s_q, &r, portMAX_DELAY);
        bool heard = false;
        if (strcmp(r.id, done)) {
            play(&r);
            heard = !s_stop;
            strlcpy(done, r.id, sizeof done);
        }
        free(r.pcm);
        cJSON *ack = cJSON_CreateObject();
        cJSON_AddStringToObject(ack, "type", "ack");
        cJSON_AddStringToObject(ack, "id", r.id);
        char *msg = cJSON_PrintUnformatted(ack);
        xSemaphoreTake(s_mx, portMAX_DELAY);
        bool acked = s_ws && s_linked &&
                     esp_websocket_client_send_text(s_ws, msg, (int)strlen(msg), pdMS_TO_TICKS(1000)) >= 0;
        xSemaphoreGive(s_mx);
        if (heard && r.ask && acked) live_listen(); /* after the ack: it starts the 15 minutes */
        cJSON_free(msg);
        cJSON_Delete(ack);
    }
}

void notify_init(void)
{
    s_q = xQueueCreate(4, sizeof(reminder_t));
    s_mx = xSemaphoreCreateMutex();
    s_eg = xEventGroupCreate();
    spk_set_volume(g_cfg.volume);
    xTaskCreatePinnedToCore(link_task, "notify", 6144, NULL, 4, NULL, 0);
    xTaskCreatePinnedToCore(player_task, "player", 4096, NULL, 4, NULL, 0);
}
