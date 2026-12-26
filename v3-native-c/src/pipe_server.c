#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pipe_server.h"
#include "aether_protocol.h"
#include "aether_pipeline.h"
#include "aeth_cache.h"
#include "aeth_program.h"

static int read_exact(HANDLE h, void *buf, DWORD bytes) {
    uint8_t *p = (uint8_t*)buf; DWORD total = 0;
    while (total < bytes) {
        DWORD got = 0;
        if (!ReadFile(h, p + total, bytes - total, &got, NULL) || got == 0) return -1;
        total += got;
    }
    return 0;
}

int aeth_serve_pipe_once(const wchar_t *out_ppm, const wchar_t *out_aeth, size_t heap_limit) {
    HANDLE pipe = CreateNamedPipeW(AETH_PIPE_NAME, PIPE_ACCESS_DUPLEX, PIPE_TYPE_BYTE | PIPE_READMODE_BYTE | PIPE_WAIT, 1, 65536, 65536, 0, NULL);
    if (pipe == INVALID_HANDLE_VALUE) { printf("PIPE_SERVER cannot create %ls (error %lu)\n", AETH_PIPE_NAME, GetLastError()); return 1; }
    printf("PIPE_SERVER listening on %ls ...\n", AETH_PIPE_NAME); fflush(stdout);
    if (!ConnectNamedPipe(pipe, NULL) && GetLastError() != ERROR_PIPE_CONNECTED) { printf("PIPE_SERVER connect failed (%lu)\n", GetLastError()); CloseHandle(pipe); return 2; }
    printf("PIPE_SERVER sender connected\n"); fflush(stdout);
    AethPipeline p; aeth_pipeline_init(&p);
    AethCache cache; aeth_cache_init(&cache, heap_limit);
    uint64_t packets = 0, bytes = 0; int rc = 0; char err[160] = {0};
    for (;;) {
        AethPacketHeader h;
        if (read_exact(pipe, &h, sizeof h)) break;
        if (h.bytes > 64u * 1024u * 1024u) { rc = -1; strcpy(err, "oversized packet"); break; }
        uint8_t *buf = (uint8_t*)malloc(sizeof h + h.bytes);
        if (!buf) { rc = -2; strcpy(err, "out of memory"); break; }
        memcpy(buf, &h, sizeof h);
        if (h.bytes && read_exact(pipe, buf + sizeof h, h.bytes)) { free(buf); rc = -3; strcpy(err, "truncated payload"); break; }
        if (aeth_pipeline_apply(&p, buf, sizeof h + h.bytes)) { rc = -4; strncpy(err, p.error, sizeof err - 1); err[sizeof err - 1] = 0; free(buf); break; }
        if (h.type == CMD_PRESENT) {
            int ar = aeth_cache_add(&cache, p.rgb, p.rgb_bytes, (uint32_t)p.width, (uint32_t)p.height);
            if (ar) { snprintf(err, sizeof err, "cache add rejected (%d), heap quota=%llu", ar, (unsigned long long)cache.heap_limit); rc = -5; free(buf); break; }
        }
        packets++; bytes += sizeof h + h.bytes;
        free(buf);
    }
    DisconnectNamedPipe(pipe); CloseHandle(pipe);
    printf("PIPE_SERVER stream received packets=%llu bytes=%llu frames=%u draws=%u presents=%u commands(yuv=%u) error=%s\n", (unsigned long long)packets, (unsigned long long)bytes, cache.frame_count, p.draw_calls, p.presented_frames, p.yuv_frames, err[0] ? err : "none");
    if (rc) { aeth_cache_free(&cache); aeth_pipeline_reset(&p); return 4; }
    if (cache.frame_count == 0) { printf("PIPE_SERVER no PRESENT frame received\n"); return 5; }
    if (out_ppm && out_ppm[0]) { if (aeth_write_ppm(out_ppm, cache.frames[cache.frame_count - 1], (int)cache.width, (int)cache.height)) rc = 6; }
    if (out_aeth && out_aeth[0]) { if (aeth_cache_save(&cache, out_aeth, err, sizeof err)) { printf("PIPE_SERVER .aeth save error: %s\n", err); rc = 7; } }
    char verr[160] = {0};
    if (!rc && aeth_cache_validate(&cache, verr, sizeof verr)) rc = 8;
    uint64_t out_hash = aeth_pipeline_hash(cache.frames[cache.frame_count - 1], cache.frame_bytes);
    printf("PIPE_SERVER RESULT %s frames=%u width=%u height=%u heap_used=%llu heap_limit=%llu last_frame_hash=%016llx\n", rc == 0 ? "PASS" : "FAIL", cache.frame_count, cache.width, cache.height, (unsigned long long)cache.heap_used, (unsigned long long)cache.heap_limit, (unsigned long long)out_hash);
    aeth_cache_print_metrics(&cache);
    aeth_cache_free(&cache); aeth_pipeline_reset(&p);
    return rc;
}
