#include "config.h"

#include <stdlib.h>
#include <string.h>

#include "esp_log.h"
#include "nvs.h"
#include "nvs_flash.h"

#define NS "byte"
static const char *TAG = "config";

byte_config_t g_cfg = {.volume = 70};

static bool get_str(nvs_handle_t h, const char *key, char *out, size_t cap)
{
    size_t len = cap;
    if (nvs_get_str(h, key, out, &len) == ESP_OK && out[0]) return true;
    ESP_LOGE(TAG, "missing setting: %s", key); /* the key name only, never its value */
    return false;
}

bool config_load(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    nvs_handle_t h;
    if (nvs_open(NS, NVS_READONLY, &h) != ESP_OK) {
        ESP_LOGE(TAG, "no settings: run tools/provision.sh and flash out/nvs.bin");
        return false;
    }
    bool ok = get_str(h, "ssid", g_cfg.ssid, sizeof g_cfg.ssid);
    get_str(h, "pass", g_cfg.pass, sizeof g_cfg.pass); /* an open network has none */
    ok &= get_str(h, "host", g_cfg.host, sizeof g_cfg.host);
    ok &= get_str(h, "cn", g_cfg.cn, sizeof g_cfg.cn);
    ok &= get_str(h, "refresh", g_cfg.refresh, sizeof g_cfg.refresh);

    size_t len = 0;
    if (nvs_get_str(h, "ca", NULL, &len) == ESP_OK && len > 1) {
        g_cfg.ca = malloc(len);
        nvs_get_str(h, "ca", g_cfg.ca, &len);
    } else {
        ESP_LOGE(TAG, "missing setting: ca");
        ok = false;
    }
    uint8_t vol;
    if (nvs_get_u8(h, "vol", &vol) == ESP_OK && vol <= 100) g_cfg.volume = vol;
    nvs_close(h);
    return ok;
}

static void put(const char *key, const char *str, int u8)
{
    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) != ESP_OK) return;
    esp_err_t err = str ? nvs_set_str(h, key, str) : nvs_set_u8(h, key, (uint8_t)u8);
    if (err == ESP_OK) err = nvs_commit(h);
    if (err != ESP_OK) ESP_LOGE(TAG, "could not save %s: %s", key, esp_err_to_name(err));
    nvs_close(h);
}

void config_save_refresh(const char *token)
{
    strlcpy(g_cfg.refresh, token, sizeof g_cfg.refresh);
    put("refresh", token, 0);
}

void config_save_volume(int volume)
{
    g_cfg.volume = volume;
    put("vol", NULL, volume);
}
