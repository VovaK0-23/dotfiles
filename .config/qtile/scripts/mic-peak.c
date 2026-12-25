// Build with cc -O2 mic-peak.c -lpulse -o mic-peak
// Request only the peak amplitude of each 50 ms interval from the server.
#include <pulse/pulseaudio.h>
#include <stdio.h>
#include <stdlib.h>
#include <math.h>
#include <signal.h>
#include <sys/prctl.h>
#include <unistd.h>

static void peaks(pa_stream *stream, size_t bytes, void *data) {
    (void)bytes;
    (void)data;
    const void *buf;
    size_t n;
    if (pa_stream_peek(stream, &buf, &n) < 0) exit(1);
    if (!n) return;
    float level = 0;
    if (buf) {
        const float *samples = buf;
        for (size_t i = 0; i < n / sizeof(float); i++) {
            float value = fabsf(samples[i]);
            if (value > level) level = value;
        }
    }
    pa_stream_drop(stream);
    if (printf("%.6f\n", level) < 0 || fflush(stdout)) exit(1);
}

static void stream_state(pa_stream *s, void *data) {
    (void)data;
    if (!PA_STREAM_IS_GOOD(pa_stream_get_state(s))) exit(1);
}

static void connected(pa_context *ctx, void *device) {
    pa_context_state_t state = pa_context_get_state(ctx);
    if (!PA_CONTEXT_IS_GOOD(state)) exit(1);
    if (state != PA_CONTEXT_READY) return;
    pa_sample_spec spec = {PA_SAMPLE_FLOAT32NE, 20, 1};
    pa_buffer_attr attr = {UINT32_MAX, UINT32_MAX, UINT32_MAX, UINT32_MAX, sizeof(float)};
    pa_stream *s = pa_stream_new(ctx, "Mic level", &spec, NULL);
    if (!s) exit(1);
    pa_stream_set_state_callback(s, stream_state, NULL);
    pa_stream_set_read_callback(s, peaks, NULL);
    if (pa_stream_connect_record(s, device, &attr, PA_STREAM_PEAK_DETECT |
            PA_STREAM_DONT_MOVE | PA_STREAM_ADJUST_LATENCY) < 0)
        exit(1);
}

int main(int argc, char **argv) {
    if (argc != 2 || prctl(PR_SET_PDEATHSIG, SIGTERM) || getppid() == 1) return 1;
    pa_mainloop *loop = pa_mainloop_new();
    if (!loop) return 1;
    pa_context *ctx = pa_context_new(pa_mainloop_get_api(loop), "Qtile mic meter");
    if (!ctx) return 1;
    pa_context_set_state_callback(ctx, connected, argv[1]);
    if (pa_context_connect(ctx, NULL, PA_CONTEXT_NOAUTOSPAWN, NULL) < 0) return 1;
    return pa_mainloop_run(loop, NULL);
}
