#pragma once
#include <stdbool.h>
#include <stddef.h>

#include "esp_err.h"
#include "esp_event.h"
#include "esp_websocket_client.h"

void net_init(void);
bool net_up(void);
bool net_auth_failed(void); /* the refresh token was refused: provision the device again */

/* A fresh access token (Spec 8 device session), refreshed when older than 50 minutes. */
esp_err_t net_token(char *out, size_t cap);

/* Open wss://<host><path> with the bearer token and Caddy's pinned root; NULL on failure. */
esp_websocket_client_handle_t net_ws(const char *path, esp_event_handler_t handler);
