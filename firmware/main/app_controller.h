/* Portable PIP state coordinator: gestures -> actions, host frames -> model, local timer,
 * offline event log, link supervision and rendering. Pure C99, shared by device + sim_rlcd. */
#ifndef APP_CONTROLLER_H
#define APP_CONTROLLER_H

#include <stdbool.h>
#include <stdint.h>

#include "button_gestures.h"
#include "local_timer.h"
#include "pip_protocol.h"
#include "rlcd_fb.h"
#include "ui_model.h"

#define APP_LINK_TIMEOUT_MS 3000u
#define APP_HEARTBEAT_MS 1000u
#define APP_SLEEP_IDLE_MS (15u * 60u * 1000u)
#define APP_BREAK_MS (5u * 60u * 1000u)
#define APP_TOAST_MS 2000u
#define APP_ACK_TOAST_MS 6000u      /* host confirmations, e.g. "Alarm set: Wed 05:00" */
#define APP_DETAIL_TOAST_MS 10000u  /* a toast with a second line (a reminder's note) stays longer to be read */
#define APP_RING_CHIME_MS 2500u     /* offline ringing: repeat the alarm chime... */
#define APP_RING_CHIME_FOR_MS 60000u /* ...for one minute */
#define APP_ALARMS_MAX 8
#define APP_INDOOR_HOLD_MS (5u * 60u * 1000u) /* keep showing the last good indoor reading this long */
#define APP_FW_VERSION "1.15.0" /* keep in sync with PROJECT_VER in firmware/CMakeLists.txt */

typedef enum {
    CHIME_START = 1, CHIME_DONE, CHIME_PAUSE, CHIME_ALARM, CHIME_OFFLINE, CHIME_CONFIRM,
    CHIME_NUDGE, /* soft "5 minutes left" */
    CHIME_WRAP   /* "time to wrap up" (1 minute left) */
} chime_id_t;

#define APP_VOICE_MAX_S 600u /* a voice message may run 10 minutes */
#define APP_CUE_5MIN_S 300u  /* focus cue: "5 minutes left"... */
#define APP_CUE_5MIN_MIN_TOTAL_MS (8u * 60u * 1000u) /* ...only for steps of 8+ minutes */
#define APP_CUE_WRAP_S 60u   /* focus cue: "time to wrap up" */
#define APP_CUE_WRAP_MIN_TOTAL_MS (3u * 60u * 1000u)
#define APP_MEETING_LINK_GRACE_MS 120000u /* a meeting survives a PC link drop this long */
#define APP_VOICE_AUTO 5u               /* AUDIO_START activity: "say what it's about" - the PC decides */
#define APP_VOICE_ANSWER 6u             /* AUDIO_START activity: an answer the PC asked for (LISTEN frame) */
#define APP_AUTO_NO_SPEECH_MS 3000u     /* wake word, then silence this long: open the picker instead */
#define APP_AUTO_WAIT_MS 5000u          /* speech, then silence this long before the PC decided: send anyway */
/* hands-free recordings end on a pause this long after real speech (longer once they've talked 20 s: long brain
 * dumps have thinking pauses); a KEY press sends at once. 1.2 s / 2.5 s cut people off mid-thought. */
#define APP_QUIET_END_MS 3500u
#define APP_QUIET_END_LONG_MS 5000u
#define APP_QUIET_LONG_AFTER_MS 20000u
#define APP_NO_SPEECH_END_MS 6000u      /* hands-free, nothing said this long: give up */
#define APP_DUPLEX_CHIME_VOL 60u        /* a chime played while the mic records (wake / activity heard) */
#define APP_AUDIO_END_CANCELLED 2u      /* AUDIO_END reason: nothing to transcribe (auto-listen timed out) */

typedef struct {
    uint32_t free_heap_b, free_psram_b;
    int32_t batt_mv; /* -1 unknown */
    bool rtc_ok, display_ok, audio_ok;
    char i2c_addrs[48];
    char reset_reason[24];
    uint32_t dropped_audio_chunks;
    char extra[1024]; /* device-only JSON members (no braces): wifi (+ saved networks, away link) / ota / wake */
} app_diag_t;

typedef struct {
    void *ctx;
    void (*send)(void *ctx, uint8_t type, uint8_t flags, uint16_t seq, const uint8_t *payload, uint16_t len);
    void (*chime)(void *ctx, uint8_t chime_id);
    void (*capture)(void *ctx, bool start, uint32_t stream_id); /* PTT mic capture on/off */
    void (*diag)(void *ctx, app_diag_t *d);
    /* host->device voice stream: AUDIO_START_OUT / AUDIO_DATA_OUT (u32 stream, u16 seq, mono PCM16 16 kHz) / END */
    void (*play)(void *ctx, uint8_t type, const uint8_t *payload, uint16_t len);
    /* setup without the PC app (device only, ADR-045): 0 stop, 1 Wi-Fi hotspot for a phone, 2 WPS, 3 pair a PC */
    void (*setup)(void *ctx, int mode);
} app_io_t;

typedef struct {
    char id[24];
    char title[40];
    uint32_t epoch_s;
    uint8_t chime_id;
    bool enabled;
    bool fired;
} app_alarm_t;

typedef struct {
    ui_model_t m;
    rlcd_fb_t fb;
    local_timer_t timer;
    local_timer_t brk;
    oev_queue_t oev;
    gestures_t gest;
    app_io_t io;
    bool is_sim;

    uint32_t now_ms;
    uint32_t last_rx_ms;
    bool ever_linked;
    uint32_t last_hb_ms;
    uint32_t boot_id;
    uint32_t event_seq;
    uint32_t state_rev;
    uint32_t calendar_rev;
    uint16_t tx_seq;
    uint16_t pending_oev_seq; /* seq of unacked OFFLINE_EVENTS frame, 0 = none */
    uint32_t pending_oev_ms;

    bool epoch_valid;
    uint32_t epoch_s_at;  /* epoch seconds at epoch_ms_at */
    uint32_t epoch_ms_at;
    int16_t tz_offset_min;
    /* the user's day (CALENDAR_SYNC day_end/day_start): from day_end until day_start PIP shows only what's coming
     * up. Minutes after local midnight; the window may wrap past midnight */
    bool day_win;
    uint16_t day_end_min, day_start_min;

    char next_step_id[24];
    uint32_t idle_since_ms;
    uint32_t toast_until_ms;
    uint32_t toast_id;      /* last host toast shown (each id is shown once) */
    uint32_t ring_since_ms;
    uint32_t ring_chime_ms;
    uint32_t stream_id;
    uint32_t listen_start_ms;
    ui_state_t state_before_alarm;
    char alarm_id[24];
    app_alarm_t alarms[APP_ALARMS_MAX];
    uint8_t alarm_count;
    bool dirty;
    uint32_t crc_errors;

    mascot_anim_t anim;
    ui_state_t prev_state;
    uint32_t state_since_ms; /* for the stuck-state watchdog */
    ui_state_t state_before_pick;
    uint32_t pick_since_ms;
    uint32_t error_since_ms;
    bool error_local; /* raised by the device itself (vs. pushed by the host) */
    bool hands_free;  /* recording started by the wake word: the device ends it on silence */
    uint32_t meeting_link_lost_ms; /* 0 = link fine (meeting recording only) */
    bool voice_auto;   /* listening after the wake word, waiting for the PC to hear which activity was said */
    bool vad_reset;    /* audio task: restart the end-of-speech clock (the activity was just decided) */
    bool voice_cancel; /* audio task: the next AUDIO_END says "cancelled" */
    /* an answer the PC asked for (LISTEN): its own end-of-speech timing, read by the audio task; 0 = the defaults */
    uint16_t listen_quiet_ms, listen_no_speech_ms, listen_max_s;
    ui_state_t state_before_meeting;
    uint16_t note_max_s; /* a voice note's cap from LISTEN (0 = none) */
    ui_state_t state_before_setup;
    uint32_t indoor_ok_ms; /* last good SHTC3 reading */
    bool indoor_seen;

    /* screen slide transitions: the pages slide, PIP stays put on top (buffers are heap: PSRAM on the device) */
    ui_screen_t shown_screen;
    bool shown_valid;
    bool sliding;
    int8_t slide_dir;
    uint32_t slide_start_ms, slide_last_ms, slide_dur_ms;
    struct app_slide_s *slide;
} app_t;

#define APP_PICK_TIMEOUT_MS 20000u
#define APP_STUCK_MS 420000u /* device-side watchdog for TRANSCRIBING / THINKING (10 min of audio + Kimi) */
#define APP_STUCK_LISTEN_MS ((APP_VOICE_MAX_S + 60u) * 1000u) /* LISTENING: the longest message + slack */
#define APP_ERROR_FLASH_MS 2400u

void app_init(app_t *a, const app_io_t *io, uint32_t now_ms, uint32_t boot_id, bool is_sim);
void app_tick(app_t *a, uint32_t now_ms);
void app_button_sample(app_t *a, btn_id_t btn, bool pressed, uint32_t now_ms);
void app_on_gesture(app_t *a, const gesture_event_t *e);
void app_on_frame(app_t *a, const pip_frame_t *f);
void app_set_epoch(app_t *a, uint32_t epoch_s);
/* Is the user's day over at local minute now_min? From end_min (inclusive) until start_min, wrapping midnight. */
bool app_day_over(uint16_t now_min, uint16_t end_min, uint16_t start_min);
uint32_t app_epoch_now(const app_t *a);
void app_set_battery(app_t *a, int pct);
void app_set_audio_level(app_t *a, uint8_t level);
void app_set_indoor(app_t *a, bool valid, int16_t temp_c10, uint8_t hum);
void app_local_error(app_t *a, const char *title, const char *text);
/* Scene tags for PIP on the current screen (see PIP_TAG in mascot.h). */
uint32_t app_scene_tags(const app_t *a);
/* Wake word heard: start a hands-free voice message (returns false when PIP can't listen right now). */
bool app_voice_wake(app_t *a);
/* LISTEN from the PC: open the mic hands-free for a short answer (activity APP_VOICE_ANSWER). False when PIP is
 * busy (recording, alarm, error, setup...) or not linked. */
bool app_voice_listen(app_t *a, uint16_t max_s, uint16_t quiet_ms, uint16_t no_speech_ms);
/* LISTEN activity 7: record a voice note on the meeting screen until KEY hold or RECORD_STOP (max_s: optional
 * cap, 0 = none). False when PIP is busy or not linked. */
bool app_note_record(app_t *a, uint16_t max_s);
/* RECORD_STOP from the PC: end the recording in progress (stream 0 = whichever) as a KEY hold would. False when
 * nothing records or the stream id doesn't match. */
bool app_record_stop(app_t *a, uint32_t stream);
/* End a hands-free recording (silence detected / time limit). */
void app_voice_end(app_t *a);
/* Wake word, then no speech: stop listening (nothing is transcribed) and open the activity picker. */
void app_voice_auto_timeout(app_t *a);
/* The PC heard which activity was said after the wake word (UI_UPDATE voice_stream/voice_activity). */
void app_voice_auto_decided(app_t *a, uint32_t stream, const char *activity);
/* Stop a meeting recording (KEY hold, or the PC link stayed down too long). */
void app_meeting_end(app_t *a, const char *toast);
/* Setup screen: open it (hold BOOT on the home screen), and the device's progress (setup status, seconds left,
 * hotspot name + password, pairing code, detail: network / reason / address) */
void app_setup_open(app_t *a);
void app_setup_start(app_t *a, int mode); /* open it straight in one mode (1 = Wi-Fi with a phone) */
void app_setup_update(app_t *a, int status, uint16_t left_s, const char *ssid, const char *pass, const char *code,
                      const char *detail);
/* Re-render into a->fb if anything changed (or a slide transition is running); returns true when the panel
 * needs a flush. */
bool app_render_if_dirty(app_t *a);

/* internal (shared between app_*.c files) */
void app_send(app_t *a, uint8_t type, bool ack, const uint8_t *payload, uint16_t len);
void app_toast(app_t *a, const char *msg);
void app_toast_for(app_t *a, const char *msg, uint32_t ms);
void app_stop_voice(app_t *a);
void app_sync_timer_to_model(app_t *a);
void app_send_offline_events(app_t *a);
void app_send_diag(app_t *a);
void app_send_heartbeat(app_t *a);
void app_ring_alarm(app_t *a, const char *id, const char *title, const char *hhmm, uint8_t audio);
void app_apply_ui_update(app_t *a, const char *json, size_t n);
void app_apply_calendar(app_t *a, const char *json, size_t n);
const char *app_state_name(ui_state_t s);
ui_state_t app_state_from_name(const char *s);

#endif
