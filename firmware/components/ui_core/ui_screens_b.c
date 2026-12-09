/* Screens 07-11: step done, today's calendar, alarm, needs confirmation, standalone sleep. */
#include <stdio.h>
#include <string.h>

#include "mascot.h"
#include "ui_layout.h"
#include "ui_render.h"

static void headline(rlcd_fb_t *fb, const font_t *f, int y, const char *s, ui_meta_t *meta)
{
    text_draw_bold(fb, f, CONTENT_X, y, s, INK_BLACK);
    ui_meta_add(meta, "primary_text", CONTENT_X, y, text_width(f, s) + 1, f->line_h, -1);
}

/* Step done: the step just finished gets one quiet line with a tick; the step that comes next is the hero - a framed
 * module with a black UP NEXT band, its title large and its length (the eye goes forward, not back) */
#define NEXT_X CONTENT_X
#define NEXT_W (CONTENT_W + 1)
#define NEXT_Y 84
#define NEXT_BAND_H 20
#define NEXT_C 5

static void next_band(rlcd_fb_t *fb, int x, int y, int w, int h, int c)
{
    fb_fill_rect(fb, x + c, y, w - 2 * c, h, INK_BLACK);
    fb_fill_rect(fb, x, y + c, w, h - c, INK_BLACK);
    fb_fill_triangle(fb, x, y + c, x + c, y, x + c, y + c, INK_BLACK);
    fb_fill_triangle(fb, x + w - 1, y + c, x + w - 1 - c, y, x + w - 1 - c, y + c, INK_BLACK);
}

void ui_screen_done(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_top(fb, m, meta);
    ui_chrome_mascot(fb, m, PIP_EXPR_DONE, "Nice!", meta);
    const char *done = m->done_title[0] ? m->done_title : "Step complete";
    /* the finished step: a tick and one or two quiet lines */
    fb_line(fb, CONTENT_X + 1, 49, CONTENT_X + 4, 53, 2, INK_BLACK);
    fb_line(fb, CONTENT_X + 4, 53, CONTENT_X + 10, 45, 2, INK_BLACK);
    text_draw_bold(fb, &FONT_12B, CONTENT_X + 16, 42, "Done", INK_BLACK);
    int dx = CONTENT_X + 16 + text_width(&FONT_12B, "Done") + 6;
    int n = text_draw_wrap(fb, &FONT_12, dx, 42, CONTENT_R - dx, 2, 1, done, INK_BLACK);
    ui_meta_add(meta, "secondary_text", CONTENT_X, 42, CONTENT_W, n * (FONT_12.line_h + 1), -1);
    if (m->next_step_title[0]) {
        int bottom = BAR_Y - 8;
        next_band(fb, NEXT_X, NEXT_Y, NEXT_W, NEXT_BAND_H, NEXT_C);
        fb_rect(fb, NEXT_X, NEXT_Y + NEXT_C, NEXT_W, bottom - NEXT_Y - NEXT_C, 2, INK_BLACK);
        text_draw_bold(fb, &FONT_12B, NEXT_X + 10, NEXT_Y + (NEXT_BAND_H - FONT_12B.line_h) / 2, "UP NEXT", INK_WHITE);
        /* a lit key on the band: a white dot with a black core */
        fb_fill_circle(fb, NEXT_X + NEXT_W - 14, NEXT_Y + NEXT_BAND_H / 2, 5, INK_WHITE);
        fb_fill_circle(fb, NEXT_X + NEXT_W - 14, NEXT_Y + NEXT_BAND_H / 2, 2, INK_BLACK);
        ui_meta_add(meta, "primary_text", NEXT_X, NEXT_Y, NEXT_W, NEXT_BAND_H, -1);
        int ty = NEXT_Y + NEXT_BAND_H + 8;
        int k = text_draw_wrap(fb, &FONT_20B, NEXT_X + 10, ty, NEXT_W - 20, 3, 2, m->next_step_title, INK_BLACK);
        ui_meta_add(meta, "next_step", NEXT_X + 10, ty, NEXT_W - 20, k * (FONT_20B.line_h + 2), -1);
        char len[24];
        snprintf(len, sizeof len, "%u min", (unsigned)m->next_step_min);
        int ly = bottom - 8 - FONT_16B.line_h;
        fb_hline(fb, NEXT_X + 10, ly - 6, NEXT_W - 20, 1, INK_BLACK);
        text_draw(fb, &FONT_16B, NEXT_X + 10, ly, len, INK_BLACK);
        ui_hint_t h[] = {{ICON_PLAY, "Start"}, {ICON_CHECK, "Rest"}};
        ui_chrome_bar(fb, m, h, 2, meta);
    } else {
        headline(fb, &FONT_24B, 96, "All done!", meta);
        const char *fin = "Every step finished. Well done.";
        int k = text_draw_wrap(fb, &FONT_14B, CONTENT_X, 136, CONTENT_W, 2, 2, fin, INK_BLACK);
        ui_meta_add(meta, "next_step", CONTENT_X, 136, CONTENT_W, k * (FONT_14B.line_h + 2), -1);
        ui_hint_t h[] = {{ICON_CHECK, "ok"}};
        ui_chrome_bar(fb, m, h, 1, meta);
    }
}

static void kind_mark(rlcd_fb_t *fb, int x, int y, const agenda_item_t *it)
{
    /* task: box (ticked when done; filled with a "!" when important) - reminder: ring - alarm: bell-ish filled dot -
     * meeting item to decide: diamond - synced calendar event: a calendar sheet */
    if (it->kind == 2) {
        fb_fill_circle(fb, x + 5, y + 7, 5, INK_BLACK);
        fb_fill_rect(fb, x + 4, y + 11, 3, 3, INK_BLACK);
    } else if (it->kind == 1) {
        fb_fill_circle(fb, x + 5, y + 7, 5, INK_BLACK);
        fb_fill_circle(fb, x + 5, y + 7, 3, INK_WHITE);
    } else if (it->kind == 3) {
        fb_fill_triangle(fb, x + 5, y + 1, x + 11, y + 7, x - 1, y + 7, INK_BLACK);
        fb_fill_triangle(fb, x + 5, y + 13, x + 11, y + 7, x - 1, y + 7, INK_BLACK);
        fb_fill_triangle(fb, x + 5, y + 4, x + 8, y + 7, x + 2, y + 7, INK_WHITE);
        fb_fill_triangle(fb, x + 5, y + 10, x + 8, y + 7, x + 2, y + 7, INK_WHITE);
    } else if (it->kind == 4) {
        fb_rect(fb, x, y + 3, 11, 10, 1, INK_BLACK);
        fb_fill_rect(fb, x, y + 3, 11, 4, INK_BLACK);
        fb_fill_rect(fb, x + 2, y + 1, 2, 3, INK_BLACK);
        fb_fill_rect(fb, x + 7, y + 1, 2, 3, INK_BLACK);
    } else if (it->imp && !it->done) {
        fb_fill_rect(fb, x, y + 2, 11, 11, INK_BLACK);
        fb_fill_rect(fb, x + 4, y + 4, 3, 5, INK_WHITE);
        fb_fill_rect(fb, x + 4, y + 10, 3, 2, INK_WHITE);
    } else {
        fb_rect(fb, x, y + 2, 11, 11, 2, INK_BLACK);
        if (it->done) {
            fb_line(fb, x + 2, y + 7, x + 4, y + 10, 2, INK_BLACK);
            fb_line(fb, x + 4, y + 10, x + 9, y + 4, 2, INK_BLACK);
        }
    }
}

/* after the user's end of day the calendar page lists only what's coming up (the next days' open items) */
static void daily_coming_up(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_mascot(fb, m, PIP_EXPR_READY, "Later", meta);
    headline(fb, &FONT_20B, 40, "Coming up", meta);
    fb_hline(fb, CONTENT_X, 66, CONTENT_W, 2, INK_BLACK);
    int y = 72;
    if (m->upcoming_count == 0) {
        int n = text_draw_wrap(fb, &FONT_14B, CONTENT_X, y + 4, CONTENT_W, 2, 2, "Nothing coming up. Rest well.", INK_BLACK);
        ui_meta_add(meta, "checklist_rows", CONTENT_X, y + 4, CONTENT_W, n * (FONT_14B.line_h + 2), -1);
    } else {
        const int row_h = 20, mx = CONTENT_X + 78, title_x = CONTENT_X + 96;
        int rows = m->upcoming_count > UI_UPCOMING_MAX ? UI_UPCOMING_MAX : m->upcoming_count;
        fb_vline(fb, mx + 5, y + 4, rows * row_h - 6, 1, INK_BLACK);
        for (int i = 0; i < rows; i++) {
            const upcoming_item_t *u = &m->upcoming[i];
            int ry = y + i * row_h;
            text_draw(fb, &FONT_12B, CONTENT_X, ry + 1, u->day, INK_BLACK);
            text_draw(fb, &FONT_12, CONTENT_X + 36, ry + 1, u->hhmm[0] ? u->hhmm : "any", INK_BLACK);
            agenda_item_t it = {.kind = u->kind};
            fb_fill_rect(fb, mx - 1, ry + 1, 13, 14, INK_WHITE);
            kind_mark(fb, mx, ry, &it);
            text_draw_fit(fb, &FONT_12B, title_x, ry + 1, CONTENT_R - title_x, u->title, INK_BLACK);
        }
        ui_meta_add(meta, "checklist_rows", CONTENT_X, y, CONTENT_W, rows * row_h, -1);
    }
    char sum[48];
    snprintf(sum, sizeof sum, "Today is done \xC2\xB7 Parked: %u", (unsigned)m->parked_count);
    text_draw_fit(fb, &FONT_11, CONTENT_X, 240, CONTENT_W, sum, INK_BLACK);
    ui_meta_add(meta, "summary_text", CONTENT_X, 240, CONTENT_W, FONT_11.line_h, -1);
    ui_hint_t h[] = {{ICON_ARROW, "Focus"}, {ICON_CYCLE, "2x: Back"}, {-1, "BOOT hold: Day"}};
    ui_chrome_bar(fb, m, h, 3, meta);
}

static int hhmm_min(const char *s)
{
    if (!(s[0] >= '0' && s[0] <= '2' && s[1] >= '0' && s[1] <= '9' && s[2] == ':' && s[3] >= '0' && s[3] <= '5' &&
          s[4] >= '0' && s[4] <= '9')) {
        return -1;
    }
    return (s[0] - '0') * 600 + (s[1] - '0') * 60 + (s[3] - '0') * 10 + (s[4] - '0');
}

/* Today as a lit key (the app's TimeGrid): the date white on black, how much of the day is done on the right */
static void daily_lit_band(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    const int y = 40, h = 23;
    fb_fill_rrect(fb, CONTENT_X, y, CONTENT_W, h, 5, INK_BLACK);
    const char *date = m->date_label[0] ? m->date_label : "Today";
    int rw = 0;
    if (m->today_total > 0) {
        char done[16];
        snprintf(done, sizeof done, "%u/%u done", (unsigned)m->today_done, (unsigned)m->today_total);
        rw = text_width(&FONT_12B, done) + 8;
        text_draw(fb, &FONT_12B, CONTENT_R - rw + 1, y + (h - FONT_12B.line_h) / 2, done, INK_WHITE);
    }
    text_draw_fit(fb, &FONT_16B, CONTENT_X + 7, y + (h - FONT_16B.line_h) / 2, CONTENT_W - 14 - rw, date, INK_WHITE);
    ui_meta_add(meta, "primary_text", CONTENT_X, y, CONTENT_W, h, -1);
}

/* time readout + a segmented meter of the user's day gone (their day start -> end, else the whole day) */
static void day_meter(rlcd_fb_t *fb, const ui_model_t *m, int now, int y, ui_meta_t *meta)
{
    int from = 0, to = 24 * 60, t = now;
    if (m->day_win) {
        from = m->day_start_min;
        to = m->day_end_min > m->day_start_min ? m->day_end_min : m->day_end_min + 24 * 60;
        if (t < from) {
            t += 24 * 60; /* after midnight inside a day that ends after midnight */
        }
    }
    int gone = t <= from ? 0 : (t >= to ? to - from : t - from), span = to - from;
    char clock[8], left[16];
    snprintf(clock, sizeof clock, "%02d:%02d", now / 60, now % 60);
    int rest = span - gone;
    if (rest >= 60) {
        snprintf(left, sizeof left, "%dh left", (rest + 30) / 60);
    } else {
        snprintf(left, sizeof left, "%dm left", rest);
    }
    text_draw(fb, &FONT_14B, CONTENT_X, y, clock, INK_BLACK);
    int lw = text_width(&FONT_11, left);
    text_draw(fb, &FONT_11, CONTENT_R - lw, y + 2, left, INK_BLACK);
    const int segs = 12, gap = 2, x0 = CONTENT_X + text_width(&FONT_14B, "00:00") + 7;
    int w = CONTENT_R - lw - 7 - x0, sw = (w - (segs - 1) * gap) / segs;
    int lit = span > 0 ? (gone * segs + span / 2) / span : 0;
    for (int i = 0; i < segs; i++) {
        int sx = x0 + i * (sw + gap);
        if (i < lit) {
            fb_fill_rect(fb, sx, y + 4, sw, 9, INK_BLACK);
        } else {
            fb_rect(fb, sx, y + 4, sw, 9, 1, INK_BLACK);
        }
    }
    ui_meta_add(meta, "day_meter", CONTENT_X, y, CONTENT_W, 16, -1);
}

/* The next thing as the hero readout: the first open item still ahead, else an open item without a time, else
 * one that was due earlier today. Returns the y below it. */
static int daily_hero(rlcd_fb_t *fb, const ui_model_t *m, int now, int y, ui_meta_t *meta)
{
    const agenda_item_t *ahead = NULL, *untimed = NULL, *earlier = NULL;
    for (int i = 0; i < m->today_count; i++) {
        const agenda_item_t *it = &m->today[i];
        int mins = hhmm_min(it->hhmm);
        if (it->done) {
            continue;
        }
        if (mins < 0) {
            untimed = untimed ? untimed : it;
        } else if (now < 0 || mins >= now) {
            ahead = ahead ? ahead : it;
        } else {
            earlier = earlier ? earlier : it;
        }
    }
    const agenda_item_t *hero = ahead ? ahead : (untimed ? untimed : earlier);
    char label[32], title[64];
    if (!hero) {
        const char *s = m->today_count ? "All done today. Nice work." : "Nothing scheduled today. Breathe.";
        int n = text_draw_wrap(fb, &FONT_14B, CONTENT_X, y + 4, CONTENT_W, 2, 2, s, INK_BLACK);
        ui_meta_add(meta, "next_item", CONTENT_X, y + 4, CONTENT_W, n * (FONT_14B.line_h + 2), -1);
        return y + 4 + n * (FONT_14B.line_h + 2) + 3;
    }
    if (hero == ahead && now >= 0) {
        int d = hhmm_min(hero->hhmm) - now;
        if (d < 1) {
            snprintf(label, sizeof label, "NEXT \xC2\xB7 now");
        } else if (d < 60) {
            snprintf(label, sizeof label, "NEXT \xC2\xB7 in %d min", d);
        } else if (d % 60 == 0) {
            snprintf(label, sizeof label, "NEXT \xC2\xB7 in %dh", d / 60);
        } else {
            snprintf(label, sizeof label, "NEXT \xC2\xB7 in %dh %02dm", d / 60, d % 60);
        }
    } else {
        snprintf(label, sizeof label, "%s", hero == untimed ? "NEXT \xC2\xB7 any time" : "STILL OPEN \xC2\xB7 earlier today");
    }
    text_draw(fb, &FONT_11, CONTENT_X, y, label, INK_BLACK);
    snprintf(title, sizeof title, "%s%s%s%s", hero->imp ? "! " : "", hero->hhmm, hero->hhmm[0] ? " " : "", hero->title);
    text_draw_fit(fb, &FONT_16B, CONTENT_X, y + FONT_11.line_h + 1, CONTENT_W, title, INK_BLACK);
    int h = FONT_11.line_h + 1 + FONT_16B.line_h;
    ui_meta_add(meta, "next_item", CONTENT_X, y, CONTENT_W, h, -1);
    return y + h + 3;
}

void ui_screen_daily(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_top(fb, m, meta);
    if (m->day_over) {
        daily_coming_up(fb, m, meta);
        return;
    }
    ui_chrome_mascot(fb, m, PIP_EXPR_READY, "Today", meta);
    int now = m->clock_valid ? (int)m->hh * 60 + (int)m->mm : -1;
    daily_lit_band(fb, m, meta);
    if (now >= 0) {
        day_meter(fb, m, now, 67, meta);
    }
    int y = daily_hero(fb, m, now, now >= 0 ? 86 : 70, meta);
    fb_hline(fb, CONTENT_X, y, CONTENT_W, 1, INK_BLACK);
    y += 4;
    int shown = 0;
    if (m->today_count > 0) {
        /* timeline: time column, rail with a mark per item, title (struck through when done) */
        const int row_h = 19, tx = CONTENT_X, mx = CONTENT_X + 42, title_x = CONTENT_X + 60;
        int fit = (236 - y) / row_h;
        int rows = m->today_count > fit ? fit : m->today_count;
        shown = rows;
        bool now_drawn = false;
        fb_vline(fb, mx + 5, y + 4, rows * row_h - 6, 1, INK_BLACK);
        for (int i = 0; i < rows; i++) {
            const agenda_item_t *it = &m->today[i];
            int ry = y + i * row_h;
            int mins = hhmm_min(it->hhmm);
            if (!now_drawn && now >= 0 && mins > now && i > 0) { /* "now" above the first future item (row 0: the rule) */
                fb_fill_triangle(fb, mx - 2, ry - 3, mx - 2, ry + 3, mx + 3, ry, INK_BLACK);
                for (int dx = title_x; dx < CONTENT_R; dx += 3) {
                    fb_set(fb, dx, ry, INK_BLACK);
                }
            }
            now_drawn = now_drawn || (now >= 0 && mins > now);
            text_draw(fb, &FONT_12B, tx, ry + 1, it->hhmm[0] ? it->hhmm : "any", INK_BLACK);
            fb_fill_rect(fb, mx - 1, ry + 1, 13, 14, INK_WHITE);
            kind_mark(fb, mx, ry, it);
            text_draw_fit(fb, it->done ? &FONT_12 : &FONT_12B, title_x, ry + 1, CONTENT_R - title_x, it->title, INK_BLACK);
            if (it->done) {
                int w = text_width(&FONT_12, it->title);
                w = w > CONTENT_R - title_x ? CONTENT_R - title_x : w;
                fb_hline(fb, title_x, ry + 8, w, 1, INK_BLACK);
            }
        }
        ui_meta_add(meta, "checklist_rows", CONTENT_X, y, CONTENT_W, rows * row_h, -1);
    }
    char sum[80], more[24] = "";
    if (m->today_count > shown) {
        snprintf(more, sizeof more, "+%d more \xC2\xB7 ", m->today_count - shown);
    }
    snprintf(sum, sizeof sum, "%sTomorrow: %u \xC2\xB7 Parked: %u", more, (unsigned)m->tomorrow_count,
             (unsigned)m->parked_count);
    text_draw_fit(fb, &FONT_11, CONTENT_X, 240, CONTENT_W, sum, INK_BLACK);
    ui_meta_add(meta, "summary_text", CONTENT_X, 240, CONTENT_W, FONT_11.line_h, -1);
    ui_hint_t h[] = {{ICON_ARROW, "Focus"}, {ICON_CYCLE, "2x: Back"}, {-1, "BOOT hold: Day"}};
    ui_chrome_bar(fb, m, h, 3, meta);
}

void ui_screen_alarm(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_top(fb, m, meta);
    ui_chrome_mascot(fb, m, PIP_EXPR_ALARM, "Alarm!", meta);
    char pill[24];
    snprintf(pill, sizeof pill, "ALARM \xC2\xB7 %s", m->alarm_hhmm[0] ? m->alarm_hhmm : "--:--");
    ui_inverted_pill(fb, &FONT_16B, CONTENT_X, 44, pill, meta, "alarm_pill");
    const char *title = m->alarm_title[0] ? m->alarm_title : "Alarm";
    int n = text_draw_wrap(fb, &FONT_20B, CONTENT_X, 80, CONTENT_W, 3, 2, title, INK_BLACK);
    text_draw_wrap(fb, &FONT_20B, CONTENT_X + 1, 80, CONTENT_W, 3, 2, title, INK_BLACK);
    ui_meta_add(meta, "primary_text", CONTENT_X, 80, CONTENT_W, n * (FONT_20B.line_h + 2), -1);
    fb_icon(fb, CONTENT_X, 190, m->alarm_audio ? ICON_MIC : ICON_BELL, INK_BLACK);
    text_draw(fb, &FONT_12B, CONTENT_X + 24, 192, m->alarm_audio ? "Voice wake-up, then chimes" : "Chimes", INK_BLACK);
    ui_meta_add(meta, "audio_indicator", CONTENT_X, 190, CONTENT_W, 18, -1);
    ui_hint_t h[] = {{-1, "KEY: Snooze 5m"}, {-1, "2x/BOOT: Dismiss"}};
    ui_chrome_bar(fb, m, h, 2, meta);
}

void ui_screen_confirm(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_top(fb, m, meta);
    ui_chrome_mascot(fb, m, PIP_EXPR_THINKING, "Check", meta);
    headline(fb, &FONT_20B, 44, "Confirm Time", meta);
    const char *q = m->clarification[0] ? m->clarification : "Is this time right?";
    /* question framed as a card so it reads as "the thing to answer" */
    int n = text_draw_wrap(NULL, &FONT_14B, 0, 0, CONTENT_W - 20, 4, 3, q, INK_BLACK);
    int card_h = n * 20 + 16;
    fb_rrect(fb, CONTENT_X, 80, CONTENT_W, card_h, 10, 2, INK_BLACK);
    text_draw_wrap(fb, &FONT_14B, CONTENT_X + 10, 88, CONTENT_W - 20, 4, 3, q, INK_BLACK);
    ui_meta_add(meta, "question_card", CONTENT_X, 80, CONTENT_W, card_h, -1);
    text_draw(fb, &FONT_11, CONTENT_X, 226, "Edit in Companion App", INK_BLACK);
    ui_meta_add(meta, "calm_text", CONTENT_X, 226, text_width(&FONT_11, "Edit in Companion App"), FONT_11.line_h, -1);
    ui_hint_t h[] = {{ICON_CHECK, "Confirm"}, {ICON_ARROW, "Dismiss"}};
    ui_chrome_bar(fb, m, h, 2, meta);
}

void ui_screen_sleep(rlcd_fb_t *fb, const ui_model_t *m, ui_meta_t *meta)
{
    ui_chrome_top(fb, m, meta);
    int err = m->state == UI_STATE_ERROR_RECOVERABLE;
    ui_chrome_mascot(fb, m, PIP_EXPR_SLEEP, err ? "Hmm!" : "Zzz", meta);
    headline(fb, &FONT_24B, 44, err ? "Hiccup" : "Resting", meta);
    if (m->clock_valid) {
        char t[8];
        snprintf(t, sizeof t, "%02u:%02u", (unsigned)m->hh, (unsigned)m->mm);
        text_draw(fb, &FONT_64, CONTENT_X, 80, t, INK_BLACK);
        ui_meta_add(meta, "timer_digits", CONTENT_X, 88, text_width(&FONT_64, t), FONT_64.line_h - 22, -1);
    }
    char buf[48];
    if (err) {
        snprintf(buf, sizeof buf, "%s", m->toast[0] ? m->toast : "Reconnect USB to resync");
    } else if (m->next_alarm_hhmm[0]) {
        snprintf(buf, sizeof buf, "Next alarm %s", m->next_alarm_hhmm);
    } else {
        snprintf(buf, sizeof buf, "No alarms set");
    }
    text_draw_fit(fb, &FONT_14B, CONTENT_X, 184, CONTENT_W, buf, INK_BLACK);
    ui_meta_add(meta, "secondary_text", CONTENT_X, 184, CONTENT_W, FONT_14B.line_h, -1);
    ui_hint_t h[] = {{-1, "Press any key to wake"}};
    ui_chrome_bar(fb, m, h, 1, meta);
}
