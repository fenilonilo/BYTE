idf_component_register(
    SRCS "app_main.c" "audio.c" "config.c" "dsp.c" "face.c" "live.c" "net.c" "notify.c" "view.c"
    INCLUDE_DIRS "."
    PRIV_REQUIRES esp_driver_i2s esp_driver_spi esp_driver_gpio esp_driver_ledc esp_lcd
                  esp_wifi esp_netif esp_event esp_http_client esp_timer nvs_flash json)
