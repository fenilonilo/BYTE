/* Byte's ESP32-S3 body: tap the screen (or BOOT) to talk; reminders and alarms arrive on their
 * own. Phase 1 has no wake word: "Ei Byte" needs a microWakeWord model (see README). */
#include "audio.h"
#include "config.h"
#include "esp_log.h"
#include "face.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "live.h"
#include "net.h"
#include "notify.h"

static const char *TAG = "byte";
static volatile bool s_muted, s_configured;

static face_t current_face(void)
{
    if (!s_configured || net_auth_failed()) return FACE_SETUP;
    if (notify_ringing()) return FACE_ALARM;
    if (s_muted) return FACE_MUTED;
    if (!net_up()) return FACE_OFFLINE;
    switch (live_state()) {
    case LIVE_CONNECTING: return FACE_THINK;
    case LIVE_ON: return spk_busy() ? FACE_SPEAK : FACE_LISTEN;
    default: return FACE_IDLE;
    }
}

static int mouth(void)
{
    return spk_level();
}

static bool linked(void)
{
    return notify_linked();
}

static void on_tap(void)
{
    if (notify_stop()) return; /* first tap silences a ringing alarm */
    if (s_muted || !s_configured) return;
    live_tap();
}

static void on_mute(void)
{
    s_muted = !s_muted;
    if (s_muted) live_stop();
    ESP_LOGI(TAG, "mic %s", s_muted ? "muted" : "on");
}

static void on_mic(const int16_t *pcm, size_t n)
{
    if (!s_muted) live_on_mic(pcm, n);
}

void app_main(void)
{
    s_configured = config_load();
    audio_init(on_mic);
    face_hooks_t hooks = {.face = current_face, .mouth = mouth, .wifi = net_up, .linked = linked,
                          .on_tap = on_tap, .on_mute = on_mute};
    face_init(&hooks);
    if (!s_configured) {
        ESP_LOGE(TAG, "not provisioned: see firmware/README.md");
        return; /* the face shows "?" and the tasks above keep running */
    }
    net_init();
    live_init();
    notify_init();
    ESP_LOGI(TAG, "Byte is up");
}
