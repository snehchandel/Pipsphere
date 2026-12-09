/* sim_rlcd --tcp: virtual PIP device speaking protocol v1 over a TCP socket.
 * Runs the real app_controller, gesture FSM, local timer and 1-bit renderer in real time. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "app_controller.h"
#include "sim_net.h"

#define SCRIPT_MAX 16

typedef struct {
    uint32_t at_ms;
    uint8_t btn;
    bool pressed;
} raw_step_t;

typedef struct {
    sim_sock_t client;
    raw_step_t script[SCRIPT_MAX];
    int script_n;
    bool level[BTN_COUNT];
    app_t app;
    /* --mic <file>: a WAV (16 kHz mono PCM16, header skipped) or raw PCM16 streamed as the microphone */
    const char *mic_path;
    FILE *mic;
    uint32_t mic_stream, mic_next_ms, mic_samples;
    uint16_t mic_chunk;
} sim_t;

#define MIC_CHUNK_SAMPLES 320u /* 20 ms at 16 kHz, as on the device */

static sim_t S;

static void sim_send(void *ctx, uint8_t type, uint8_t flags, uint16_t seq, const uint8_t *payload, uint16_t len)
{
    static uint8_t out[PIP_MAX_FRAME];
    sim_t *s = (sim_t *)ctx;
    if (s->client == SIM_SOCK_INVALID) {
        return;
    }
    size_t n = pip_encode(type, flags, seq, payload, len, out, sizeof out);
    if (n && sim_sock_send_all(s->client, out, n) != 0) {
        sim_sock_close(s->client);
        s->client = SIM_SOCK_INVALID;
        printf("[sim] host disconnected (send)\n");
    }
}

static void sim_chime(void *ctx, uint8_t id)
{
    (void)ctx;
    printf("[sim] chime %u\n", (unsigned)id);
}

static void mic_close(sim_t *s)
{
    if (s->mic) {
        fclose(s->mic);
        s->mic = NULL;
    }
}

static void sim_capture(void *ctx, bool start, uint32_t stream_id)
{
    sim_t *s = (sim_t *)ctx;
    mic_close(s);
    if (start && s->mic_path) {
        s->mic = fopen(s->mic_path, "rb");
        if (s->mic) {
            char riff[4] = {0};
            if (fread(riff, 1, 4, s->mic) != 4 || memcmp(riff, "RIFF", 4) != 0 || fseek(s->mic, 44, SEEK_SET) != 0) {
                (void)fseek(s->mic, 0, SEEK_SET); /* raw PCM16 */
            }
        }
        s->mic_stream = stream_id;
        s->mic_next_ms = sim_now_ms();
        s->mic_samples = 0;
        s->mic_chunk = 0;
    }
    printf("[sim] mic capture %s (stream %lu)%s\n", start ? "on" : "off", (unsigned long)stream_id,
           s->mic ? " - streaming the --mic file" : (start ? " - simulator has no microphone" : ""));
    if (!start) {
        pip_audio_end_t e = {stream_id, 0, 0, 0, s->mic_stream == stream_id ? s->mic_samples : 0};
        uint8_t b[12];
        app_send(&s->app, PIP_AUDIO_END, true, b, (uint16_t)pip_pack_audio_end(&e, b));
    }
}

/* real-time pacing: one 20 ms AUDIO_DATA frame (u32 stream, u16 chunk, 640 B PCM) per 20 ms; silence after the
 * file ends, so recording still stops the way it does on PIP (KEY release, a click, the PC) */
static void mic_pump(sim_t *s, uint32_t now)
{
    static uint8_t pkt[6 + MIC_CHUNK_SAMPLES * 2u];
    while (s->mic && (int32_t)(now - s->mic_next_ms) >= 0) {
        size_t got = fread(pkt + 6, 1, MIC_CHUNK_SAMPLES * 2u, s->mic);
        memset(pkt + 6 + got, 0, MIC_CHUNK_SAMPLES * 2u - got);
        memcpy(pkt, &s->mic_stream, 4); /* little-endian host */
        memcpy(pkt + 4, &s->mic_chunk, 2);
        s->mic_chunk++;
        s->mic_samples += MIC_CHUNK_SAMPLES;
        s->mic_next_ms += 20u;
        app_send(&s->app, PIP_AUDIO_DATA, false, pkt, (uint16_t)sizeof pkt);
    }
}

/* setup screen in the simulator: no radio, so show what PIP would (a hotspot name, a code) */
static void sim_setup(void *ctx, int mode)
{
    sim_t *sim = (sim_t *)ctx;
    if (mode == 1) {
        app_setup_update(&sim->app, 1, 600, "PIP-5e1d", "K7QM2XRA", "", "");
    } else if (mode == 2) {
        app_setup_update(&sim->app, 1, 120, "", "", "", "");
    } else if (mode == 3) {
        app_setup_update(&sim->app, 1, 600, "", "", "ABCD-EFGH-JK23", "pip-5e1d.local");
    }
}

static void sim_play(void *ctx, uint8_t type, const uint8_t *payload, uint16_t len)
{
    (void)ctx;
    (void)payload;
    static unsigned long bytes;
    if (type == PIP_AUDIO_START_OUT) {
        bytes = 0;
    } else if (type == PIP_AUDIO_DATA_OUT && len > 6) {
        bytes += (unsigned long)(len - 6);
    } else if (type == PIP_AUDIO_END_OUT) {
        printf("[sim] voice stream received: %lu bytes (simulator has no speaker)\n", bytes);
    }
}

static void sim_diag(void *ctx, app_diag_t *d)
{
    (void)ctx;
    snprintf(d->reset_reason, sizeof d->reset_reason, "SIM_START");
    snprintf(d->i2c_addrs, sizeof d->i2c_addrs, "sim");
    d->rtc_ok = true;
    d->display_ok = true;
    d->audio_ok = false;
}

static void script_add(uint32_t at, uint8_t btn, bool pressed)
{
    if (S.script_n < SCRIPT_MAX) {
        S.script[S.script_n].at_ms = at;
        S.script[S.script_n].btn = btn;
        S.script[S.script_n].pressed = pressed;
        S.script_n++;
    }
}

static void on_sim_input(const pip_sim_input_t *in, uint32_t now)
{
    uint8_t b = in->btn_id ? BTN_BOOT : BTN_KEY;
    if (in->action == 0) {
        script_add(now, b, true);
        script_add(now + 80, b, false);
    } else if (in->action == 1) {
        script_add(now, b, true);
        script_add(now + 80, b, false);
        script_add(now + 200, b, true);
        script_add(now + 280, b, false);
    } else {
        script_add(now, b, true);
        script_add(now + (in->hold_ms ? in->hold_ms : 1300u), b, false);
    }
}

static void run_script(uint32_t now)
{
    int k = 0;
    for (int i = 0; i < S.script_n; i++) {
        if (S.script[i].at_ms <= now) {
            S.level[S.script[i].btn] = S.script[i].pressed;
        } else {
            S.script[k++] = S.script[i];
        }
    }
    S.script_n = k;
}

static void seed_offline_events(const char *spec)
{
    /* "KIND:ref_id[:remaining_ms],..." e.g. "STEP_COMPLETE:abc123" */
    char buf[512];
    snprintf(buf, sizeof buf, "%s", spec);
    for (char *tok = strtok(buf, ","); tok; tok = strtok(NULL, ",")) {
        char *ref = strchr(tok, ':');
        if (!ref) {
            continue;
        }
        *ref++ = 0;
        char *rem = strchr(ref, ':');
        uint32_t ms = 0;
        if (rem) {
            *rem++ = 0;
            ms = (uint32_t)strtoul(rem, NULL, 10);
        }
        oev_kind_t k = strcmp(tok, "STEP_SPLIT") == 0      ? OEV_STEP_SPLIT
                       : strcmp(tok, "TIMER_DELTA") == 0   ? OEV_TIMER_DELTA
                       : strcmp(tok, "ALARM_ACK") == 0     ? OEV_ALARM_ACK
                                                           : OEV_STEP_COMPLETE;
        oev_push(&S.app.oev, k, ref, ms, (uint32_t)time(NULL));
        printf("[sim] queued offline event %s %s\n", oev_kind_name((uint8_t)k), ref);
    }
}

static void on_frame(const pip_frame_t *f, uint32_t now)
{
    pip_sim_input_t in;
    if (f->type == PIP_SIM_INPUT && pip_unpack_sim_input(f->payload, f->len, &in)) {
        on_sim_input(&in, now);
    }
    app_on_frame(&S.app, f);
}

int sim_tcp_run(const char *host, int port, const char *offline_events, const char *mic_path)
{
    S.mic_path = mic_path;
    uint32_t last_rx = 0;
    if (sim_net_init() != 0) {
        return 1;
    }
    sim_sock_t ls = sim_listen(host, port);
    if (ls == SIM_SOCK_INVALID) {
        fprintf(stderr, "[sim] cannot listen on %s:%d\n", host, port);
        return 1;
    }
    S.client = SIM_SOCK_INVALID;
    app_io_t io = {&S, sim_send, sim_chime, sim_capture, sim_diag, sim_play, sim_setup};
    uint32_t now = sim_now_ms();
    app_init(&S.app, &io, now, (uint32_t)time(NULL), true);
    app_set_epoch(&S.app, (uint32_t)time(NULL));
    app_set_battery(&S.app, -1); /* simulator has no battery: shown as "--%" */
    if (offline_events) {
        seed_offline_events(offline_events);
    }
    printf("[sim] PIP virtual device listening on %s:%d\n", host, port);
    fflush(stdout);
    pip_parser_t parser;
    pip_parser_init(&parser);
    static uint8_t rx[8192];
    for (;;) {
        if (S.client == SIM_SOCK_INVALID) {
            S.client = sim_accept(ls, 10);
            if (S.client != SIM_SOCK_INVALID) {
                pip_parser_init(&parser);
                printf("[sim] host connected\n");
                fflush(stdout);
            }
        } else {
            int n = sim_recv(S.client, rx, sizeof rx, 10);
            if (n < 0) {
                sim_sock_close(S.client);
                S.client = SIM_SOCK_INVALID;
                printf("[sim] host disconnected\n");
                fflush(stdout);
            }
            now = sim_now_ms();
            S.app.now_ms = now;
            pip_frame_t f;
            for (int i = 0; i < n; i++) {
                if (pip_parser_feed(&parser, rx[i], &f)) {
                    on_frame(&f, now);
                }
            }
            if (n > 0) {
                last_rx = now;
            } else if (parser.len > 0 && now - last_rx >= 20u) {
                while (pip_parser_idle(&parser, &f)) { /* stalled partial frame: resync */
                    on_frame(&f, now);
                }
            }
            S.app.crc_errors = parser.crc_errors;
        }
        now = sim_now_ms();
        run_script(now);
        if (S.client != SIM_SOCK_INVALID) {
            mic_pump(&S, now);
        }
        app_button_sample(&S.app, BTN_KEY, S.level[BTN_KEY], now);
        app_button_sample(&S.app, BTN_BOOT, S.level[BTN_BOOT], now);
        app_tick(&S.app, now);
        app_render_if_dirty(&S.app);
        fflush(stdout);
    }
}
