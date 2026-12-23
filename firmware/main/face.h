#pragma once
#include <stdbool.h>

typedef enum {
    FACE_IDLE,
    FACE_LISTEN,
    FACE_THINK,
    FACE_SPEAK,
    FACE_MUTED,
    FACE_OFFLINE,
    FACE_ALARM,
    FACE_SETUP,
    FACE_LIVELY, /* the idle faces of each mood; FACE_IDLE is the normal one */
    FACE_SLEEPY,
    FACE_WORRIED,
    FACE_PROUD,
    FACE_FOCUS,
} face_t;

typedef struct {
    face_t face;
    int minutes; /* left of the focus, drawn under the face; 0: no number */
    bool mark;   /* attention: something finished or failed */
} view_t;

typedef struct {
    view_t (*view)(void);    /* what Byte is doing now */
    int (*mouth)(void);      /* 0..100 while speaking */
    bool (*wifi)(void);      /* left status dot */
    bool (*linked)(void);    /* right status dot: reminders link up */
    void (*on_tap)(void);    /* screen touched or BOOT pressed */
    void (*on_mute)(void);   /* mute button pressed */
} face_hooks_t;

/* Display, backlight, touch and buttons; redraws only when the picture changes. */
void face_init(const face_hooks_t *hooks);
