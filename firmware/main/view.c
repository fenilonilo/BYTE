#include "view.h"

#include <ctype.h>
#include <stddef.h>
#include <string.h>

#define MAX_MINUTES 999      /* three digits on the screen */

/* Days from 1970-01-01 of a date (Howard Hinnant's civil-date algorithm); newlib has no timegm,
 * and mktime would depend on TZ. */
static int64_t days_since_epoch(int y, int m, int d)
{
    y -= m <= 2;
    int era = y / 400, yoe = y - era * 400;
    int doy = (153 * (m > 2 ? m - 3 : m + 9) + 2) / 5 + d - 1;
    int doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    return (int64_t)era * 146097 + doe - 719468;
}

/* True when s starts with the pattern, where 'd' stands for one digit. */
static bool shaped(const char *s, const char *pattern)
{
    for (; *pattern; s++, pattern++)
        if (*pattern == 'd' ? !isdigit((unsigned char)*s) : *s != *pattern) return false;
    return true;
}

static int two(const char *s)
{
    return (s[0] - '0') * 10 + (s[1] - '0');
}

/* The server's isoformat(), "2026-12-23T14:05:00[.ffffff]-03:00", to epoch seconds; 0 otherwise. */
static int64_t parse_iso(const char *s)
{
    if (!s || !shaped(s, "dddd-dd-ddTdd:dd:dd")) return 0;
    const char *zone = s + 19;
    if (zone[0] == '.' && isdigit((unsigned char)zone[1]))
        for (zone++; isdigit((unsigned char)*zone); zone++) {}
    if ((*zone != '+' && *zone != '-') || !shaped(zone + 1, "dd:dd") || zone[6]) return 0;
    int year = two(s) * 100 + two(s + 2), month = two(s + 5), day = two(s + 8);
    int hour = two(s + 11), minute = two(s + 14), second = two(s + 17);
    if (month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || second > 59)
        return 0;
    int offset = (two(zone + 1) * 60 + two(zone + 4)) * 60;
    return days_since_epoch(year, month, day) * 86400 + hour * 3600 + minute * 60 + second -
           (*zone == '-' ? -offset : offset);
}

status_t status_parse(const char *mood, const char *focus_until, const char *attention)
{
    static const char *const names[] = {[MOOD_LIVELY] = "animado", [MOOD_SLEEPY] = "sonolento",
                                        [MOOD_WORRIED] = "preocupado", [MOOD_PROUD] = "orgulhoso"};
    status_t s = {.focus = focus_until != NULL, .focus_until = parse_iso(focus_until)};
    for (int m = MOOD_LIVELY; mood && m <= MOOD_PROUD; m++)
        if (!strcmp(mood, names[m])) s.mood = (mood_t)m;
    s.attention = attention && (!strcmp(attention, "lynus") || !strcmp(attention, "claude"));
    return s;
}

int64_t clock_offset(int64_t offset, const char *now, int64_t uptime_s)
{
    int64_t epoch = parse_iso(now);
    return epoch ? epoch - uptime_s : offset;
}

static view_t idle_view(const status_t *s, int64_t now)
{
    static const face_t moods[] = {FACE_IDLE, FACE_LIVELY, FACE_SLEEPY, FACE_WORRIED, FACE_PROUD};
    view_t v = {.face = moods[s->mood], .mark = s->attention};
    bool timed = s->focus_until && now;
    if (!s->focus || (timed && now >= s->focus_until)) return v;
    v.face = FACE_FOCUS;
    int64_t left = timed ? (s->focus_until - now + 59) / 60 : 0;
    v.minutes = left > MAX_MINUTES ? 0 : (int)left;
    return v;
}

/* The one place that orders the faces: the first reason wins. */
view_t view_pick(const scene_t *s)
{
    if (s->setup) return (view_t){.face = FACE_SETUP};
    if (s->ringing) return (view_t){.face = FACE_ALARM};
    if (!s->online) return (view_t){.face = FACE_OFFLINE};
    if (s->muted) return (view_t){.face = FACE_MUTED};
    switch (s->live) {
    case LIVE_CONNECTING: return (view_t){.face = FACE_THINK};
    case LIVE_ON: return (view_t){.face = s->speaking ? FACE_SPEAK : FACE_LISTEN};
    case LIVE_ASKING: return (view_t){.face = FACE_LISTEN};
    case LIVE_IDLE: break;
    }
    return idle_view(&s->status, s->now);
}

bool answer_over(int64_t opened_us, int64_t now_us)
{
    return now_us - opened_us >= ECHO_TAIL_US + ANSWER_US;
}
