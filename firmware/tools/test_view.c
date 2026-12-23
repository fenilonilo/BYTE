/* Host test for main/view.c: cc -I main main/view.c tools/test_view.c && ./a.out */
#include <assert.h>
#include <stdio.h>

#include "view.h"

#define NOON 1798027200LL /* 2026-12-23T12:00:00Z */

static int64_t until(const char *text)
{
    status_t s = status_parse(NULL, text, NULL);
    assert(s.focus == (text != NULL));
    return s.focus_until;
}

static void test_focus_until(void)
{
    assert(until("2026-12-23T12:00:00+00:00") == NOON);
    assert(until("2026-12-23T09:00:00-03:00") == NOON);
    assert(until("2026-12-23T09:00:00.123456-03:00") == NOON); /* Python adds microseconds */
    assert(until("2026-12-23T17:30:00+05:30") == NOON);
    assert(until("2028-03-01T00:00:00+00:00") - until("2028-02-28T00:00:00+00:00") == 2 * 86400);
    assert(until(NULL) == 0);
    const char *bad[] = {"", "2026-12-23", "2026-12-23T12:00:00", "2026-12-23T12:00:00Z",
                         "2026-12-23 12:00:00+00:00", "2026-13-23T12:00:00+00:00",
                         "2026-12-23T24:00:00+00:00", "2026-12-23T12:00:00+0000",
                         "2026-12-23T12:00:00+00:00x", "2026-12-23T12:00:00.+00:00",
                         " 026-12-23T12:00:00+00:00", "amanha"};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++) assert(until(bad[i]) == 0);
}

static void test_status_fields(void)
{
    status_t s = status_parse("preocupado", NULL, "lynus");
    assert(s.mood == MOOD_WORRIED && !s.focus && s.attention);
    assert(status_parse("animado", NULL, "claude").attention);
    assert(status_parse("sonolento", NULL, NULL).mood == MOOD_SLEEPY);
    assert(status_parse("orgulhoso", NULL, NULL).mood == MOOD_PROUD);
    assert(status_parse("animado", NULL, NULL).mood == MOOD_LIVELY);
    s = status_parse("furioso", NULL, "outro");
    assert(s.mood == MOOD_NORMAL && !s.attention);
    assert(status_parse(NULL, NULL, NULL).mood == MOOD_NORMAL);
}

/* Every reason to show something at once; each test removes the ones that beat it. */
static scene_t everything(void)
{
    return (scene_t){.setup = true, .ringing = true, .online = false, .muted = true,
                     .live = LIVE_ON, .now = NOON,
                     .status = {.mood = MOOD_PROUD, .focus = true, .focus_until = NOON + 600,
                                .attention = true}};
}

static void expect(const scene_t *s, face_t face, int minutes, bool mark)
{
    view_t v = view_pick(s);
    assert(v.face == face && v.minutes == minutes && v.mark == mark);
}

static void test_priority(void)
{
    scene_t s = everything();
    expect(&s, FACE_SETUP, 0, false);
    s.setup = false;
    expect(&s, FACE_ALARM, 0, false);
    s.ringing = false;
    expect(&s, FACE_OFFLINE, 0, false); /* offline beats muted */
    s.online = true;
    expect(&s, FACE_MUTED, 0, false);
    s.muted = false;
    expect(&s, FACE_LISTEN, 0, false);
    s.speaking = true;
    expect(&s, FACE_SPEAK, 0, false);
    s.live = LIVE_CONNECTING;
    expect(&s, FACE_THINK, 0, false);
    s.live = LIVE_ASKING;
    expect(&s, FACE_LISTEN, 0, false);
    s.live = LIVE_IDLE;
    expect(&s, FACE_FOCUS, 10, true);
    s.status.attention = false;
    expect(&s, FACE_FOCUS, 10, false);
    s.status.focus = false;
    expect(&s, FACE_PROUD, 0, false);
    s.status.attention = true;
    expect(&s, FACE_PROUD, 0, true);
}

static void test_moods(void)
{
    const face_t faces[] = {FACE_IDLE, FACE_LIVELY, FACE_SLEEPY, FACE_WORRIED, FACE_PROUD};
    for (int m = MOOD_NORMAL; m <= MOOD_PROUD; m++) {
        scene_t s = {.online = true, .status = {.mood = (mood_t)m}};
        expect(&s, faces[m], 0, false);
    }
}

static void test_minutes_left(void)
{
    scene_t s = {.online = true, .now = NOON,
                 .status = {.mood = MOOD_SLEEPY, .focus = true, .focus_until = NOON + 1500}};
    expect(&s, FACE_FOCUS, 25, false);
    s.now = NOON + 1;
    expect(&s, FACE_FOCUS, 25, false); /* rounded up */
    s.now = NOON + 1499;
    expect(&s, FACE_FOCUS, 1, false);
    s.now = NOON + 1500;
    expect(&s, FACE_SLEEPY, 0, false); /* over, without waiting for the server */
    s.now = 0; /* time never told: the focus face, no number */
    expect(&s, FACE_FOCUS, 0, false);
    s.now = NOON;
    s.status.focus_until = 0; /* unreadable end */
    expect(&s, FACE_FOCUS, 0, false);
    s.status.focus_until = NOON + 1000000;
    expect(&s, FACE_FOCUS, 0, false); /* too far to be a focus: three digits fit */
}

static void test_clock_from_the_server(void)
{
    int64_t offset = clock_offset(0, NULL, 100);
    assert(offset == 0); /* never told: no time known */
    offset = clock_offset(offset, "2026-12-23T09:00:00.5-03:00", 100);
    assert(offset + 100 == NOON);
    assert(offset + 160 == NOON + 60); /* runs on the board's own timer */
    assert(clock_offset(offset, NULL, 500) == offset); /* missing or unreadable: kept */
    assert(clock_offset(offset, "amanha", 500) == offset);
    assert(clock_offset(offset, "2026-12-23T12:00:05+00:00", 101) == offset + 4);
}

static void test_answer_window(void)
{
    assert(!answer_over(1000, 1000));
    assert(!answer_over(1000, 1000 + ECHO_TAIL_US + ANSWER_US - 1));
    assert(answer_over(1000, 1000 + ECHO_TAIL_US + ANSWER_US));
}

int main(void)
{
    test_focus_until();
    test_status_fields();
    test_priority();
    test_moods();
    test_minutes_left();
    test_clock_from_the_server();
    test_answer_window();
    puts("view ok");
    return 0;
}
