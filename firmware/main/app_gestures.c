/* Gesture action matrix (spec v6 section 5.3): local-first state change, then report. */
#include <stdio.h>
#include <string.h>

#include "app_controller.h"

static void report(app_t *a, const gesture_event_t *e)
{
    if (a->m.link != LINK_TETHERED) {
        return;
    }
    pip_btn_event_t ev = {++a->event_seq, (uint8_t)e->btn, (uint8_t)e->gesture, e->flags, e->ts_ms};
    uint8_t b[12];
    app_send(a, PIP_BTN_EVENT, true, b, (uint16_t)pip_pack_btn_event(&ev, b));
}

static void chime(app_t *a, uint8_t id)
{
    if (a->io.chime) {
        a->io.chime(a->io.ctx, id);
    }
}

static void log_offline(app_t *a, oev_kind_t k, const char *ref, uint32_t rem)
{
    if (a->m.link == LINK_STANDALONE) {
        oev_push(&a->oev, k, ref, rem, app_epoch_now(a));
    }
}

static void end_alarm(app_t *a, bool snooze)
{
    if (snooze) {
        for (uint8_t i = 0; i < a->alarm_count; i++) {
            if (strcmp(a->alarms[i].id, a->alarm_id) == 0) {
                a->alarms[i].epoch_s = app_epoch_now(a) + 5u * 60u;
                a->alarms[i].fired = false;
            }
        }
    }
    log_offline(a, OEV_ALARM_ACK, a->alarm_id, snooze ? 1u : 0u);
    app_stop_voice(a); /* silence the spoken wake-up immediately */
    a->m.state = a->state_before_alarm == UI_STATE_ALARM_RINGING ? UI_STATE_IDLE_READY : a->state_before_alarm;
    if (a->m.state == UI_STATE_SLEEP) {
        a->m.state = UI_STATE_IDLE_READY;
    }
}

static void toggle_timer(app_t *a)
{
    if (!a->m.has_active_step) {
        app_toast(a, a->m.link == LINK_TETHERED ? "Hold KEY to plan a task" : "Plan tasks in the PIP app");
        return;
    }
    if (a->timer.state == LT_RUNNING) {
        lt_pause(&a->timer, a->now_ms);
        a->m.state = UI_STATE_PAUSED;
        log_offline(a, OEV_TIMER_DELTA, a->m.step_id, a->timer.remaining_ms);
        chime(a, CHIME_PAUSE);
    } else {
        if (a->timer.remaining_ms == 0) {
            lt_load(&a->timer, a->m.remaining_ms, a->m.step_total_ms, LT_PAUSED, a->now_ms);
        }
        lt_start(&a->timer, a->now_ms);
        a->m.state = a->timer.state == LT_RUNNING ? UI_STATE_RUNNING : a->m.state;
        log_offline(a, OEV_TIMER_DELTA, a->m.step_id, a->timer.remaining_ms);
        chime(a, CHIME_START);
    }
    app_sync_timer_to_model(a);
}

static void start_next_step(app_t *a)
{
    if (!a->next_step_id[0] || a->m.next_step_min == 0) {
        a->m.state = UI_STATE_IDLE_READY;
        return;
    }
    snprintf(a->m.step_id, sizeof a->m.step_id, "%s", a->next_step_id);
    snprintf(a->m.step_title, sizeof a->m.step_title, "%s", a->m.next_step_title);
    a->m.activity = a->m.next_activity; /* offline too, PIP acts out the step it moves on to */
    a->m.next_activity = PIP_ACT_GENERAL;
    uint32_t ms = (uint32_t)a->m.next_step_min * 60000u;
    a->m.step_index++;
    a->m.is_starter = false;
    a->m.has_active_step = true;
    a->next_step_id[0] = 0;
    a->m.next_step_title[0] = 0;
    a->m.next_step_min = 0;
    lt_load(&a->timer, ms, ms, LT_PAUSED, a->now_ms);
    lt_start(&a->timer, a->now_ms);
    a->m.state = UI_STATE_RUNNING;
    log_offline(a, OEV_TIMER_DELTA, a->m.step_id, ms);
    app_sync_timer_to_model(a);
}

static void complete_step(app_t *a)
{
    lt_stop(&a->timer);
    log_offline(a, OEV_STEP_COMPLETE, a->m.step_id, a->timer.remaining_ms);
    snprintf(a->m.done_title, sizeof a->m.done_title, "%s", a->m.step_title);
    a->m.done_activity = a->m.activity;
    a->m.has_active_step = a->next_step_id[0] != 0;
    a->m.state = UI_STATE_STEP_DONE;
    chime(a, CHIME_DONE);
    app_sync_timer_to_model(a);
}

/* KEY 2x on the Paused screen (ADR-057, the app's Restart): the step gets its full time back and waits on the start
 * screen. Offline it is logged as a timer delta with the full time, which the PC applies the same way. */
static void restart_step(app_t *a)
{
    uint32_t total = a->timer.total_ms ? a->timer.total_ms : a->m.step_total_ms;
    if (total == 0) {
        return;
    }
    lt_load(&a->timer, total, total, LT_PAUSED, a->now_ms);
    a->m.state = UI_STATE_IDLE_READY;
    log_offline(a, OEV_TIMER_DELTA, a->m.step_id, total);
    char msg[40];
    snprintf(msg, sizeof msg, "Fresh start: %u min", (unsigned)((total + 59999u) / 60000u));
    app_toast_for(a, msg, 3000);
    chime(a, CHIME_CONFIRM);
    app_sync_timer_to_model(a);
}

/* BOOT hold on the calendar page: the PC reads the day out loud on PIP (holding again stops it) */
static void read_day(app_t *a)
{
    app_toast_for(a, a->m.link == LINK_TETHERED ? "Reading your day..." : "Connect PC to hear your day", 3000);
}

static void rescue_split(app_t *a)
{
    if (!a->m.has_active_step) {
        return;
    }
    lt_tick(&a->timer, a->now_ms);
    uint32_t rem_s = (a->timer.remaining_ms + 999u) / 1000u, cur = 0, nxt = 0;
    lt_split_calc(rem_s, &cur, &nxt);
    lt_state_t st = a->timer.state == LT_STOPPED ? LT_PAUSED : a->timer.state;
    lt_load(&a->timer, cur * 1000u, cur * 1000u, st, a->now_ms);
    log_offline(a, OEV_STEP_SPLIT, a->m.step_id, cur * 1000u);
    app_toast(a, "Cut in half. Just this part.");
    app_sync_timer_to_model(a);
}

static void park_task(app_t *a)
{
    ui_state_t st = a->m.state;
    if (!a->m.has_active_step || !(st == UI_STATE_RUNNING || st == UI_STATE_PAUSED || st == UI_STATE_IDLE_READY)) {
        return;
    }
    if (a->m.link != LINK_TETHERED) {
        app_toast(a, "Connect PC to park it");
        return;
    }
    /* the BTN_EVENT already went to the PC, which parks it and pushes the new state; show it right away */
    lt_stop(&a->timer);
    app_sync_timer_to_model(a);
    a->m.has_active_step = false;
    a->m.step_id[0] = a->m.step_title[0] = a->m.task_title[0] = 0;
    a->next_step_id[0] = a->m.next_step_title[0] = 0;
    a->m.next_step_min = 0;
    a->m.parked_count++;
    a->m.state = UI_STATE_IDLE_READY;
    app_toast_for(a, "Parked for later", 3000);
    chime(a, CHIME_PAUSE);
}

static void begin_meeting(app_t *a)
{
    /* a meeting records until KEY is held again; a running focus timer waits (the PC pauses it too) */
    a->state_before_meeting = a->state_before_pick == UI_STATE_RUNNING ? UI_STATE_PAUSED : a->state_before_pick;
    if (a->timer.state == LT_RUNNING) {
        lt_pause(&a->timer, a->now_ms);
        app_sync_timer_to_model(a);
    }
    a->meeting_link_lost_ms = 0;
    a->hands_free = false;
    a->voice_auto = false;
    a->m.state = UI_STATE_MEETING;
}

static void start_capture_as(app_t *a, bool auto_pick, bool answer, uint16_t max_s)
{
    if (a->m.link != LINK_TETHERED) {
        app_toast(a, "Connect PC for Voice");
        return;
    }
    bool meeting = !auto_pick && !answer && a->m.voice_choice == UI_VOICE_MEETING;
    a->voice_auto = auto_pick;
    a->listen_quiet_ms = a->listen_no_speech_ms = a->listen_max_s = 0; /* the defaults, unless an answer */
    a->voice_cancel = false;
    a->vad_reset = true;
    a->stream_id++;
    a->listen_start_ms = a->now_ms;
    a->m.listen_elapsed_s = 0;
    a->m.listen_max_s = max_s ? max_s : (uint16_t)APP_VOICE_MAX_S;
    a->m.audio_level = 0;
    if (meeting) {
        begin_meeting(a);
    } else {
        a->m.state = UI_STATE_LISTENING;
    }
    /* the former reserved u16 carries the activity (0 brain dump, 1 calendar, 2 focus, 3 alarms, 4 meeting,
     * 5 = said after the wake word: the PC decides); max_sec 0 = no limit (meeting) */
    pip_audio_start_t s = {a->stream_id, 16000, 1, 16, (uint16_t)(meeting ? 0u : a->m.listen_max_s),
                           answer      ? (uint16_t)APP_VOICE_ANSWER
                           : auto_pick ? (uint16_t)APP_VOICE_AUTO
                                       : ui_voice_choice_activity(a->m.voice_choice)};
    uint8_t b[12];
    app_send(a, PIP_AUDIO_START, true, b, (uint16_t)pip_pack_audio_start(&s, b));
    if (a->io.capture) {
        a->io.capture(a->io.ctx, true, a->stream_id);
    }
}

static void start_capture(app_t *a, bool auto_pick) { start_capture_as(a, auto_pick, false, 0); }

static void stop_listening(app_t *a, bool timeout)
{
    if (a->m.state != UI_STATE_LISTENING) {
        return;
    }
    if (a->io.capture) {
        a->io.capture(a->io.ctx, false, a->stream_id); /* adapter sends AUDIO_END with sample count */
    }
    (void)timeout;
    a->hands_free = false;
    a->voice_auto = false;
    a->m.state = UI_STATE_TRANSCRIBING;
}

bool app_voice_wake(app_t *a)
{
    ui_state_t st = a->m.state;
    bool ok = st == UI_STATE_IDLE_READY || st == UI_STATE_RUNNING || st == UI_STATE_PAUSED || st == UI_STATE_BREAK ||
              st == UI_STATE_STEP_DONE || st == UI_STATE_SLEEP || st == UI_STATE_VOICE_PICK;
    if (!ok) {
        return false;
    }
    if (a->m.link != LINK_TETHERED) {
        app_toast(a, "Connect PC for Voice");
        return false;
    }
    a->idle_since_ms = a->now_ms;
    if (st != UI_STATE_VOICE_PICK) {
        /* first wake word: listen right away - "Meeting", "Alarms, wake me at 7"... The PC hears which activity
         * was said and tells us; silence opens the "What's it about?" picker instead (app_voice_auto_timeout). */
        a->state_before_pick = st == UI_STATE_SLEEP ? UI_STATE_IDLE_READY : st;
        a->pick_since_ms = a->now_ms;
        mascot_react(&a->anim, PIP_REACT_HOLD, a->now_ms);
        if (a->io.chime) {
            a->io.chime(a->io.ctx, CHIME_CONFIRM);
        }
        start_capture(a, true);
        a->hands_free = a->m.state == UI_STATE_LISTENING;
        a->dirty = true;
        return true;
    }
    /* wake word again while picking: talk hands-free about the highlighted activity */
    mascot_react(&a->anim, PIP_REACT_HOLD, a->now_ms);
    if (a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_START);
    }
    start_capture(a, false);
    a->hands_free = a->m.state == UI_STATE_LISTENING;
    a->dirty = true;
    return true;
}

bool app_voice_listen(app_t *a, uint16_t max_s, uint16_t quiet_ms, uint16_t no_speech_ms)
{
    ui_state_t st = a->m.state;
    bool ok = st == UI_STATE_IDLE_READY || st == UI_STATE_RUNNING || st == UI_STATE_PAUSED || st == UI_STATE_BREAK ||
              st == UI_STATE_STEP_DONE || st == UI_STATE_SLEEP;
    if (!ok || a->m.link != LINK_TETHERED) {
        return false;
    }
    a->idle_since_ms = a->now_ms;
    mascot_react(&a->anim, PIP_REACT_HOLD, a->now_ms);
    if (a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_START); /* "your turn" - played over the live mic like the wake-word chimes */
    }
    start_capture_as(a, false, true, max_s);
    a->listen_quiet_ms = quiet_ms;
    a->listen_no_speech_ms = no_speech_ms;
    a->listen_max_s = max_s;
    a->hands_free = a->m.state == UI_STATE_LISTENING;
    a->dirty = true;
    return a->hands_free;
}

bool app_note_record(app_t *a, uint16_t max_s)
{
    ui_state_t st = a->m.state;
    bool ok = st == UI_STATE_IDLE_READY || st == UI_STATE_RUNNING || st == UI_STATE_PAUSED || st == UI_STATE_BREAK ||
              st == UI_STATE_STEP_DONE || st == UI_STATE_SLEEP;
    if (!ok || a->m.link != LINK_TETHERED) {
        return false;
    }
    /* like a meeting: the meeting screen, a running focus timer waits (the PC pauses it too), only a KEY hold or
     * RECORD_STOP ends it; AUDIO_START says NOTE with max_sec = the cap (0 = none) */
    a->idle_since_ms = a->now_ms;
    a->state_before_pick = st == UI_STATE_SLEEP ? UI_STATE_IDLE_READY : st;
    a->m.voice_choice = UI_VOICE_NOTE; /* PIP plays its note-taking act */
    mascot_react(&a->anim, PIP_REACT_HOLD, a->now_ms);
    if (a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_START);
    }
    a->voice_cancel = false;
    a->vad_reset = true;
    a->listen_quiet_ms = a->listen_no_speech_ms = a->listen_max_s = 0;
    a->stream_id++;
    a->listen_start_ms = a->now_ms;
    a->m.listen_elapsed_s = 0;
    a->m.listen_max_s = max_s;
    a->m.audio_level = 0;
    begin_meeting(a);
    a->m.rec_note = true;
    a->note_max_s = max_s;
    pip_audio_start_t s = {a->stream_id, 16000, 1, 16, max_s, (uint16_t)PIP_ACTIVITY_NOTE};
    uint8_t b[12];
    app_send(a, PIP_AUDIO_START, true, b, (uint16_t)pip_pack_audio_start(&s, b));
    if (a->io.capture) {
        a->io.capture(a->io.ctx, true, a->stream_id);
    }
    app_toast_for(a, "Recording a note", 3000);
    a->dirty = true;
    return true;
}

bool app_record_stop(app_t *a, uint32_t stream)
{
    ui_state_t st = a->m.state;
    if ((st != UI_STATE_MEETING && st != UI_STATE_LISTENING) || (stream && stream != a->stream_id)) {
        return false;
    }
    if (st == UI_STATE_MEETING) {
        app_meeting_end(a, a->m.rec_note ? "Note saved - transcribing" : "Meeting saved - transcribing");
        return true;
    }
    /* a voice message: end it as the pause or KEY release would (AUDIO_END reason 0, then transcribed) */
    a->hands_free = false;
    stop_listening(a, false);
    a->dirty = true;
    return true;
}

void app_voice_auto_timeout(app_t *a)
{
    if (a->m.state != UI_STATE_LISTENING || !a->voice_auto) {
        return;
    }
    a->voice_cancel = true; /* AUDIO_END tells the PC there is nothing to transcribe */
    if (a->io.capture) {
        a->io.capture(a->io.ctx, false, a->stream_id);
    }
    a->voice_auto = false;
    a->hands_free = false;
    a->m.audio_level = 0;
    a->pick_since_ms = a->now_ms;
    a->m.state = UI_STATE_VOICE_PICK;
    a->dirty = true;
}

static int choice_for(const char *activity)
{
    static const char *const names[UI_VOICE_CHOICES] = {"CALENDAR", "BRAIN_DUMP", "FOCUS", "ALARMS", "MEETING",
                                                         "NOTE"};
    for (int i = 0; i < UI_VOICE_CHOICES; i++) {
        if (strcmp(activity, names[i]) == 0) {
            return i;
        }
    }
    return -1;
}

void app_voice_auto_decided(app_t *a, uint32_t stream, const char *activity)
{
    int c = choice_for(activity);
    if (!a->voice_auto || a->m.state != UI_STATE_LISTENING || stream != a->stream_id || c < 0) {
        return;
    }
    a->voice_auto = false;
    a->vad_reset = true; /* the message itself starts now: a fresh 6 s to begin, APP_QUIET_END_MS quiet to end */
    a->m.voice_choice = (uint8_t)c;
    mascot_react(&a->anim, PIP_REACT_NEXT, a->now_ms);
    /* acknowledge out loud and on screen that the activity was heard and is now recording: a rising "go" chime
     * (played over the live mic, see audio_task) and a toast naming the activity */
    if (c == UI_VOICE_MEETING) {
        begin_meeting(a); /* the stream keeps going; the PC already records it as a meeting */
        app_toast_for(a, "Got it: recording meeting", 4000);
    } else if (c == UI_VOICE_NOTE) {
        /* 1.15: a spoken note records like one started from the app (LISTEN activity 7): the meeting screen labelled
         * Note, no pause cut-off and no time limit, until KEY hold or RECORD_STOP. The PC already writes this stream
         * to disk as a note (speech/pipeline.py). Before, a 5 s thinking pause ended the note mid-sentence. */
        begin_meeting(a);
        a->m.rec_note = true;
        a->note_max_s = 0;
        a->m.listen_max_s = 0;
        app_toast_for(a, "Got it: recording a note", 4000);
    } else {
        char msg[40];
        snprintf(msg, sizeof msg, "Got it: %s - go ahead", ui_voice_choice_label((uint8_t)c));
        app_toast_for(a, msg, 4000);
    }
    if (a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_START);
    }
    a->dirty = true;
}

void app_meeting_end(app_t *a, const char *toast)
{
    if (a->m.state != UI_STATE_MEETING) {
        return;
    }
    a->m.rec_note = false;
    a->note_max_s = 0;
    if (a->io.capture) {
        a->io.capture(a->io.ctx, false, a->stream_id); /* adapter sends AUDIO_END: the PC transcribes it */
    }
    a->meeting_link_lost_ms = 0;
    a->m.audio_level = 0;
    ui_state_t back = a->state_before_meeting;
    a->m.state = back == UI_STATE_PAUSED && !a->m.has_active_step ? UI_STATE_IDLE_READY : back;
    if (a->m.state == UI_STATE_LISTENING || a->m.state == UI_STATE_VOICE_PICK || a->m.state == UI_STATE_MEETING) {
        a->m.state = UI_STATE_IDLE_READY;
    }
    app_toast_for(a, toast, 4000);
    if (a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_DONE);
    }
    a->dirty = true;
}

void app_voice_end(app_t *a)
{
    if (a->hands_free) {
        a->hands_free = false;
        stop_listening(a, false);
        a->dirty = true;
    }
}

static void react(app_t *a, const gesture_event_t *e)
{
    /* full-body reaction to every press: PIP turns, spins or leans in */
    pip_react_t r = PIP_REACT_NONE;
    if (a->m.state == UI_STATE_VOICE_PICK && e->btn == BTN_KEY && e->gesture == GEST_SHORT) {
        r = PIP_REACT_NEXT;
    } else if (e->gesture == GEST_SHORT) {
        r = e->btn == BTN_BOOT ? PIP_REACT_BACK : PIP_REACT_PRESS;
    } else if (e->gesture == GEST_DOUBLE) {
        r = PIP_REACT_DOUBLE;
    } else if (e->gesture == GEST_HOLD_START) {
        r = PIP_REACT_HOLD;
    }
    if (r != PIP_REACT_NONE) {
        mascot_react(&a->anim, r, a->now_ms);
    }
}

/* Setup screen (device-local, nothing is reported to the PC): a menu like the voice picker, then the chosen way
 * runs on the device (io.setup) and reports back through app_setup_update(). */
void app_setup_open(app_t *a)
{
    if (a->m.state == UI_STATE_SETUP) {
        return;
    }
    a->state_before_setup = a->m.state;
    a->m.state = UI_STATE_SETUP;
    a->m.setup_mode = SETUP_MENU;
    a->m.setup_choice = 0;
    a->m.setup_status = SETUP_ST_STARTING;
    a->dirty = true;
}

static void setup_run(app_t *a, int mode)
{
    a->m.setup_mode = (uint8_t)mode;
    a->m.setup_status = SETUP_ST_STARTING;
    a->m.setup_detail[0] = 0;
    if (a->io.setup) {
        a->io.setup(a->io.ctx, mode);
    }
}

static void setup_gesture(app_t *a, const gesture_event_t *e)
{
    ui_model_t *m = &a->m;
    bool boot = e->btn == BTN_BOOT && e->gesture == GEST_SHORT;
    if (m->setup_mode == SETUP_MENU) {
        if (e->btn == BTN_KEY && e->gesture == GEST_SHORT) {
            m->setup_choice = (uint8_t)((m->setup_choice + 1u) % UI_SETUP_CHOICES);
        } else if (e->btn == BTN_KEY && e->gesture == GEST_HOLD_START) {
            setup_run(a, m->setup_choice + 1);
        } else if (boot) {
            m->state = a->state_before_setup == UI_STATE_SETUP ? UI_STATE_IDLE_READY : a->state_before_setup;
        }
        return;
    }
    bool done = m->setup_status == SETUP_ST_JOINED || m->setup_status == SETUP_ST_PAIRED;
    if (boot) {
        if (a->io.setup) {
            a->io.setup(a->io.ctx, 0);
        }
        if (done) {
            m->state = UI_STATE_IDLE_READY;
        } else {
            m->setup_mode = SETUP_MENU;
        }
    } else if (e->btn == BTN_KEY && e->gesture == GEST_SHORT && m->setup_status == SETUP_ST_FAILED) {
        setup_run(a, m->setup_mode); /* try again */
    }
}

void app_setup_start(app_t *a, int mode)
{
    app_setup_open(a);
    setup_run(a, mode);
}

void app_setup_update(app_t *a, int status, uint16_t left_s, const char *ssid, const char *pass, const char *code,
                      const char *detail)
{
    ui_model_t *m = &a->m;
    if (m->state != UI_STATE_SETUP || m->setup_mode == SETUP_MENU) {
        return;
    }
    bool changed = m->setup_status != (uint8_t)status || m->setup_left_s != left_s || strcmp(m->setup_ssid, ssid) != 0 ||
                   strcmp(m->setup_pass, pass) != 0 || strcmp(m->setup_code, code) != 0 ||
                   strcmp(m->setup_detail, detail) != 0;
    if (!changed) {
        return;
    }
    if (status == SETUP_ST_JOINED && m->setup_status != SETUP_ST_JOINED && a->io.chime) {
        a->io.chime(a->io.ctx, CHIME_DONE);
    }
    m->setup_status = (uint8_t)status;
    m->setup_left_s = left_s;
    snprintf(m->setup_ssid, sizeof m->setup_ssid, "%s", ssid);
    snprintf(m->setup_pass, sizeof m->setup_pass, "%s", pass);
    snprintf(m->setup_code, sizeof m->setup_code, "%s", code);
    snprintf(m->setup_detail, sizeof m->setup_detail, "%s", detail);
    a->dirty = true;
}

void app_on_gesture(app_t *a, const gesture_event_t *e)
{
    ui_state_t st = a->m.state;
    a->idle_since_ms = a->now_ms;
    a->dirty = true;
    react(a, e);
    if (st == UI_STATE_SLEEP) { /* any key wakes; the waking gesture is consumed */
        a->m.state = UI_STATE_IDLE_READY;
        return;
    }
    if (st == UI_STATE_ERROR_RECOVERABLE) { /* any click dismisses the error screen */
        if (e->gesture == GEST_SHORT || e->gesture == GEST_DOUBLE) {
            report(a, e); /* host clears its error too */
            a->m.state = a->timer.state == LT_RUNNING ? UI_STATE_RUNNING : UI_STATE_IDLE_READY;
            a->m.error_title[0] = a->m.error_text[0] = 0;
            a->error_local = false;
        }
        return;
    }
    if (st == UI_STATE_SETUP) {
        setup_gesture(a, e);
        return;
    }
    if (st == UI_STATE_MEETING) { /* recording a meeting or note: only a KEY hold ends it, so a bump can't */
        if (e->btn == BTN_KEY && e->gesture == GEST_HOLD_START) {
            app_meeting_end(a, a->m.rec_note ? "Note saved - transcribing" : "Meeting saved - transcribing");
        } else if (e->gesture == GEST_SHORT || e->gesture == GEST_DOUBLE) {
            app_toast(a, a->m.rec_note ? "Hold KEY to end the note" : "Hold KEY to end the meeting");
        }
        return;
    }
    if (st == UI_STATE_VOICE_PICK) { /* device-local picker: nothing is reported to the host */
        if (e->btn == BTN_KEY && e->gesture == GEST_SHORT) {
            a->m.voice_choice = (uint8_t)((a->m.voice_choice + 1u) % UI_VOICE_CHOICES);
            a->pick_since_ms = a->now_ms;
        } else if (e->btn == BTN_KEY && e->gesture == GEST_HOLD_START) {
            start_capture(a, false);
        } else if (e->btn == BTN_BOOT && e->gesture == GEST_SHORT) {
            a->m.state = a->state_before_pick; /* back */
        }
        return;
    }
    if (st == UI_STATE_LISTENING && a->hands_free && e->btn == BTN_KEY) {
        /* hands-free recording (wake word): a KEY press sends it now instead of waiting for the pause */
        if (e->gesture == GEST_SHORT || e->gesture == GEST_HOLD_START) {
            app_voice_end(a);
        }
        return;
    }
    if (e->btn == BTN_KEY && e->gesture == GEST_HOLD_START && st != UI_STATE_ALARM_RINGING) {
        if (a->m.link != LINK_TETHERED) {
            app_toast(a, "Connect PC for Voice");
            return;
        }
        a->state_before_pick = st; /* hold KEY: first choose what the message is about */
        a->pick_since_ms = a->now_ms;
        a->m.state = UI_STATE_VOICE_PICK;
        return;
    }
    if (e->btn == BTN_KEY && e->gesture == GEST_HOLD_END) {
        stop_listening(a, (e->flags & GEST_FLAG_TIMEOUT) != 0); /* no-op unless recording */
        return;
    }
    report(a, e);
    if (st == UI_STATE_ALARM_RINGING) {
        if (e->btn == BTN_KEY && e->gesture == GEST_SHORT) {
            end_alarm(a, true);
        } else if (e->gesture != GEST_HOLD_END) {
            end_alarm(a, false);
        }
        return;
    }
    if (e->btn == BTN_KEY) {
        switch (e->gesture) {
        case GEST_SHORT:
            if (st == UI_STATE_NEEDS_CONFIRMATION) {
                a->m.state = a->m.has_active_step ? UI_STATE_PAUSED : UI_STATE_IDLE_READY;
            } else if (st == UI_STATE_STEP_DONE) {
                start_next_step(a);
            } else {
                toggle_timer(a);
            }
            break;
        case GEST_DOUBLE:
            if (st == UI_STATE_PAUSED && a->m.page == PAGE_FOCUS && a->m.has_active_step) {
                restart_step(a);
            } else {
                a->m.page = a->m.page == PAGE_FOCUS ? PAGE_AGENDA : PAGE_FOCUS;
            }
            break;
        default: break;
        }
        return;
    }
    if (e->gesture == GEST_RESCUE) {
        if (a->m.page == PAGE_AGENDA) {
            read_day(a);
            return;
        }
        if (!a->m.has_active_step && st == UI_STATE_IDLE_READY && a->m.page == PAGE_FOCUS) {
            app_setup_open(a); /* hold BOOT on the home screen: set up Wi-Fi / pair a PC without the app */
            return;
        }
        rescue_split(a);
        return;
    }
    if (e->gesture == GEST_DOUBLE) { /* BOOT 2x: park the task in progress for later (the PC keeps its steps) */
        park_task(a);
        return;
    }
    if (e->gesture != GEST_SHORT) {
        return;
    }
    if (a->m.page == PAGE_AGENDA) {
        a->m.page = PAGE_FOCUS;
    } else if (st == UI_STATE_NEEDS_CONFIRMATION) {
        a->m.state = a->m.has_active_step ? UI_STATE_PAUSED : UI_STATE_IDLE_READY;
        chime(a, CHIME_CONFIRM);
    } else if (st == UI_STATE_STEP_DONE) {
        lt_load(&a->brk, APP_BREAK_MS, APP_BREAK_MS, LT_RUNNING, a->now_ms);
        a->m.break_remaining_ms = APP_BREAK_MS;
        a->m.state = UI_STATE_BREAK;
    } else if (st == UI_STATE_BREAK) {
        lt_stop(&a->brk);
        a->m.state = a->m.has_active_step ? UI_STATE_PAUSED : UI_STATE_IDLE_READY;
    } else if (a->m.has_active_step && (st == UI_STATE_RUNNING || st == UI_STATE_PAUSED || st == UI_STATE_IDLE_READY)) {
        complete_step(a);
    }
}

void app_button_sample(app_t *a, btn_id_t btn, bool pressed, uint32_t now_ms)
{
    gesture_event_t ev[4];
    a->now_ms = now_ms;
    int n = gestures_update(&a->gest, btn, pressed, now_ms, ev, 4);
    for (int i = 0; i < n; i++) {
        app_on_gesture(a, &ev[i]);
    }
}
