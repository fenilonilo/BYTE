#pragma once
/* What the screen shows and how long a question waits: pure, tested by tools/test_view.c. */
#include <stdbool.h>
#include <stdint.h>

#include "face.h"
#include "live.h"

typedef enum { MOOD_NORMAL, MOOD_LIVELY, MOOD_SLEEPY, MOOD_WORRIED, MOOD_PROUD } mood_t;

/* The server's {"type":"status"}; zero is the normal face. */
typedef struct {
    mood_t mood;
    bool focus;
    int64_t focus_until; /* epoch seconds; 0: a focus runs but its end cannot be read */
    bool attention;
} status_t;

/* Each argument is that field's string, or NULL when missing or not a string. */
status_t status_parse(const char *mood, const char *focus_until, const char *attention);

typedef struct {
    bool setup, ringing, online, muted, speaking;
    live_state_t live;
    status_t status;
    int64_t now; /* epoch seconds; 0 while the server has not told the time */
} scene_t;

view_t view_pick(const scene_t *s);

/* Epoch minus the board's uptime, from the server's "now"; a NULL or unreadable one keeps
 * `offset`. 0: never told. */
int64_t clock_offset(int64_t offset, const char *now, int64_t uptime_s);

#define ECHO_TAIL_US 300000 /* the mic stays deaf this long after the speaker stops */
#define ANSWER_US 6000000   /* how long a question waits for its answer to start */

/* True once a question asked at opened_us is no longer waiting. */
bool answer_over(int64_t opened_us, int64_t now_us);
