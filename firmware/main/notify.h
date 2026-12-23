#pragma once
#include <stdbool.h>

#include "view.h"

void notify_init(void);
bool notify_linked(void);  /* WS /ws/notifications is up */
bool notify_ringing(void); /* a reminder or alarm is playing */
bool notify_stop(void);    /* silence what is playing; true if something was */
status_t notify_status(void); /* the server's last {"type":"status"} */
int64_t notify_now(void);     /* epoch seconds by the server's clock; 0 until it told one */
