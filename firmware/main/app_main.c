/* Byte's ESP32-S3 body: tap the screen (or BOOT) to talk; reminders and alarms arrive on their
 * own. Phase 1 has no wake word: "Ei Byte" needs a microWakeWord model (see README). */
#include <time.h>

#include "audio.h"
#include "config.h"
#include "esp_log.h"
#include "face.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "live.h"
#include "net.h"
#include "notify.h"
#include "view.h"

static const char *TAG = "byte";
static volatile bool s_muted, s_configured;

static view_t current_view(void)
{
    scene_t s = {.setup = !s_configured || net_auth_failed(),
                 .ringing = notify_ringing(),
                 .online = net_up(),
                 .muted = s_muted,
                 .speaking = spk_busy(),
                 .live = live_state(),
                 .status = notify_status(),
                 .now = time(NULL)};
    return view_pick(&s);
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
    live_set_muted(s_muted);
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
    face_hooks_t hooks = {.view = current_view, .mouth = mouth, .wifi = net_up, .linked = linked,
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
