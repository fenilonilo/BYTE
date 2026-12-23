#include "net.h"

#include <string.h>

#include "cJSON.h"
#include "config.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_netif.h"
#include "esp_netif_sntp.h"
#include "esp_timer.h"
#include "esp_wifi.h"
#include "freertos/FreeRTOS.h"
#include "freertos/semphr.h"

#define TOKEN_MAX_AGE_US (50LL * 60 * 1000000) /* access tokens live 1 h */

static const char *TAG = "net";
static volatile bool s_up, s_auth_failed;
static SemaphoreHandle_t s_mx;
static char s_access[256];
static int64_t s_access_at;

static void on_event(void *arg, esp_event_base_t base, int32_t id, void *data)
{
    if (base == WIFI_EVENT && id == WIFI_EVENT_STA_START) {
        esp_wifi_connect();
    } else if (base == WIFI_EVENT && id == WIFI_EVENT_STA_DISCONNECTED) {
        s_up = false;
        esp_wifi_connect(); /* the driver paces its own retries */
    } else if (base == IP_EVENT && id == IP_EVENT_STA_GOT_IP) {
        s_up = true;
        ESP_LOGI(TAG, "wifi up");
    }
}

void net_init(void)
{
    s_mx = xSemaphoreCreateMutex();
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    esp_netif_create_default_wifi_sta();
    /* only for the focus countdown; syncs on its own once Wi-Fi is up, nothing waits for it */
    esp_sntp_config_t sntp = ESP_NETIF_SNTP_DEFAULT_CONFIG("pool.ntp.org");
    ESP_ERROR_CHECK(esp_netif_sntp_init(&sntp));
    wifi_init_config_t init = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&init));
    esp_event_handler_register(WIFI_EVENT, ESP_EVENT_ANY_ID, on_event, NULL);
    esp_event_handler_register(IP_EVENT, IP_EVENT_STA_GOT_IP, on_event, NULL);
    wifi_config_t wc = {0};
    strlcpy((char *)wc.sta.ssid, g_cfg.ssid, sizeof wc.sta.ssid);
    strlcpy((char *)wc.sta.password, g_cfg.pass, sizeof wc.sta.password);
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_set_config(WIFI_IF_STA, &wc));
    ESP_ERROR_CHECK(esp_wifi_start());
    esp_wifi_set_ps(WIFI_PS_NONE); /* power save adds 100+ ms bursts of latency to live audio */
}

bool net_up(void)
{
    return s_up;
}

bool net_auth_failed(void)
{
    return s_auth_failed;
}

/* POST /auth/refresh; the server rotates the refresh token, so the new one is saved at once. */
static esp_err_t refresh(void)
{
    char url[128], body[256], resp[1024];
    snprintf(url, sizeof url, "https://%s/api/v1/auth/refresh", g_cfg.host);
    snprintf(body, sizeof body, "{\"refresh_token\":\"%s\"}", g_cfg.refresh); /* url-safe chars */
    esp_http_client_config_t cfg = {.url = url, .method = HTTP_METHOD_POST, .cert_pem = g_cfg.ca,
                                    .common_name = g_cfg.cn, .timeout_ms = 8000};
    esp_http_client_handle_t c = esp_http_client_init(&cfg);
    esp_http_client_set_header(c, "Content-Type", "application/json");
    esp_err_t err = esp_http_client_open(c, (int)strlen(body));
    int status = 0, got = 0;
    if (err == ESP_OK && esp_http_client_write(c, body, (int)strlen(body)) >= 0) {
        esp_http_client_fetch_headers(c);
        status = esp_http_client_get_status_code(c);
        got = esp_http_client_read_response(c, resp, sizeof resp - 1);
    }
    esp_http_client_close(c);
    esp_http_client_cleanup(c);
    if (status == 401) {
        s_auth_failed = true;
        ESP_LOGE(TAG, "refresh token refused: run tools/provision.sh again");
        return ESP_FAIL;
    }
    if (status != 200 || got <= 0) {
        ESP_LOGW(TAG, "refresh failed: %s status=%d", esp_err_to_name(err), status);
        return ESP_FAIL;
    }
    resp[got] = 0;
    cJSON *j = cJSON_Parse(resp);
    const char *acc = cJSON_GetStringValue(cJSON_GetObjectItem(j, "access_token"));
    const char *ref = cJSON_GetStringValue(cJSON_GetObjectItem(j, "refresh_token"));
    err = acc && ref && strlen(acc) < sizeof s_access ? ESP_OK : ESP_FAIL;
    if (err == ESP_OK) {
        config_save_refresh(ref);
        strlcpy(s_access, acc, sizeof s_access);
        s_access_at = esp_timer_get_time();
    }
    cJSON_Delete(j);
    return err;
}

esp_err_t net_token(char *out, size_t cap)
{
    if (!s_up || s_auth_failed) return ESP_FAIL;
    xSemaphoreTake(s_mx, portMAX_DELAY);
    esp_err_t err = ESP_OK;
    if (!s_access[0] || esp_timer_get_time() - s_access_at > TOKEN_MAX_AGE_US) err = refresh();
    if (err == ESP_OK) strlcpy(out, s_access, cap);
    xSemaphoreGive(s_mx);
    return err;
}

esp_websocket_client_handle_t net_ws(const char *path, esp_event_handler_t handler)
{
    char token[256], uri[128];
    if (net_token(token, sizeof token) != ESP_OK) return NULL;
    /* the client keeps its own copies of these strings */
    char headers[300];
    snprintf(uri, sizeof uri, "wss://%s%s", g_cfg.host, path);
    snprintf(headers, sizeof headers, "Authorization: Bearer %s\r\n", token);
    esp_websocket_client_config_t cfg = {
        .uri = uri,
        .headers = headers,
        .cert_pem = g_cfg.ca,
        .cert_common_name = g_cfg.cn, /* Caddy's certificate names BYTE_SITE, not the LAN IP */
        .buffer_size = 4096,
        .task_stack = 6144,
        .disable_auto_reconnect = true, /* the caller decides when to come back */
        .network_timeout_ms = 10000,
        .ping_interval_sec = 15,
    };
    esp_websocket_client_handle_t c = esp_websocket_client_init(&cfg);
    if (!c) return NULL;
    esp_websocket_register_events(c, WEBSOCKET_EVENT_ANY, handler, NULL);
    if (esp_websocket_client_start(c) != ESP_OK) {
        esp_websocket_client_destroy(c);
        return NULL;
    }
    return c;
}
