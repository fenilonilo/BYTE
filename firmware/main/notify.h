#pragma once
#include <stdbool.h>

void notify_init(void);
bool notify_linked(void);  /* WS /ws/notifications is up */
bool notify_ringing(void); /* a reminder or alarm is playing */
bool notify_stop(void);    /* silence what is playing; true if something was */
