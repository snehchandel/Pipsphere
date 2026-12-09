/* sim_rlcd: host-native PIP device simulator built from the exact portable firmware modules.
 *   sim_rlcd --render-all <dir>          batch render all 13 screens (PNG + meta JSON)
 *   sim_rlcd --render-acts <dir>         4 frames of every PIP act (contact sheets: tools/act_sheet.py)
 *   sim_rlcd --render-slides <dir>       frames of the screen-to-screen slide transitions
 *   sim_rlcd --bench [seconds]           render cost per screen (full / page / PIP) + frame hash
 *   sim_rlcd --tcp 127.0.0.1:18422       virtual device speaking USB protocol v1 over TCP
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int sim_render_all(const char *dir);
int sim_render_acts(const char *dir);
int sim_render_slides(const char *dir);
int sim_bench(int seconds);
int sim_tcp_run(const char *host, int port, const char *offline_events_json, const char *mic_path);

static void usage(void)
{
    fprintf(stderr, "usage: sim_rlcd --render-all|--render-acts|--render-slides <dir> | --tcp <host:port> "
                    "[--offline-events <json>] [--mic <wav|pcm16>]\n");
}

int main(int argc, char **argv)
{
    if (argc >= 3 && strcmp(argv[1], "--render-all") == 0) {
        return sim_render_all(argv[2]);
    }
    if (argc >= 3 && strcmp(argv[1], "--render-acts") == 0) {
        return sim_render_acts(argv[2]);
    }
    if (argc >= 2 && strcmp(argv[1], "--bench") == 0) {
        return sim_bench(argc >= 3 ? atoi(argv[2]) : 60);
    }
    if (argc >= 3 && strcmp(argv[1], "--render-slides") == 0) {
        return sim_render_slides(argv[2]);
    }
    if (argc >= 3 && strcmp(argv[1], "--tcp") == 0) {
        char host[64];
        const char *colon = strrchr(argv[2], ':');
        if (!colon || (size_t)(colon - argv[2]) >= sizeof host) {
            usage();
            return 2;
        }
        memcpy(host, argv[2], (size_t)(colon - argv[2]));
        host[colon - argv[2]] = 0;
        const char *offline = NULL, *mic = NULL; /* --mic: a WAV / raw PCM16 file streamed as the microphone */
        for (int i = 3; i + 1 < argc; i += 2) {
            if (strcmp(argv[i], "--offline-events") == 0) {
                offline = argv[i + 1];
            } else if (strcmp(argv[i], "--mic") == 0) {
                mic = argv[i + 1];
            } else {
                usage();
                return 2;
            }
        }
        return sim_tcp_run(host, atoi(colon + 1), offline, mic);
    }
    usage();
    return 2;
}
