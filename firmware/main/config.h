#pragma once
#include <stdbool.h>

/* Settings written by tools/provision.sh into the NVS namespace "byte"; never in source. */
typedef struct {
    char ssid[33];
    char pass[65];
    char host[64];      /* server LAN address, e.g. 192.168.0.44 */
    char cn[64];        /* name on Caddy's certificate (BYTE_SITE), e.g. byte.local */
    char refresh[201];  /* device-session refresh token (Spec 8); rotates on every refresh */
    char *ca;           /* Caddy's root certificate, PEM */
    int volume;         /* 0..100 */
} byte_config_t;

extern byte_config_t g_cfg;

bool config_load(void); /* false when anything required is missing */
void config_save_refresh(const char *token);
void config_save_volume(int volume);
