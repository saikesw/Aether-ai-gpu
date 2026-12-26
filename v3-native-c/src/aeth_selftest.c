#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "aeth_selftest.h"
#include "aeth_program.h"
#include "aether_pipeline.h"
#include "aether_gpu_core.h"
#include "aeth_cache.h"

static void join_path(wchar_t *out, int cap, const wchar_t *dir, const wchar_t *name) {
    _snwprintf_s(out, (size_t)cap, _TRUNCATE, L"%ls\\%ls", dir, name);
}

static void exe_dir(wchar_t *dir, int cap) {
    GetModuleFileNameW(NULL, dir, (DWORD)cap);
    wchar_t *slash = wcsrchr(dir, L'\\'); if (slash) *slash = 0;
}

static void reference_path(const wchar_t *dir, wchar_t *out, int cap, const wchar_t *name) {
    wchar_t candidate[700];
    _snwprintf_s(candidate, 700, _TRUNCATE, L"%ls\\tests\\%ls", dir, name);
    if (GetFileAttributesW(candidate) != INVALID_FILE_ATTRIBUTES) _snwprintf_s(out, (size_t)cap, _TRUNCATE, L"%ls", candidate);
    else {
        _snwprintf_s(candidate, 700, _TRUNCATE, L"%ls\\..\\tests\\%ls", dir, name);
        if (GetFileAttributesW(candidate) != INVALID_FILE_ATTRIBUTES) _snwprintf_s(out, (size_t)cap, _TRUNCATE, L"%ls", candidate);
        else _snwprintf_s(out, (size_t)cap, _TRUNCATE, L"tests\\%ls", name);
    }
}

static int collect_stream(AethPipeline *p, AethBytes *stream, AethCache *cache, int collect) {
    size_t off = 0; int frames = 0;
    while (off + sizeof(AethPacketHeader) <= stream->size) {
        AethPacketHeader h; memcpy(&h, stream->data + off, sizeof h);
        if (aeth_pipeline_apply(p, stream->data + off, sizeof h + h.bytes)) return -1;
        if (h.type == CMD_PRESENT) {
            frames++;
            if (collect && cache) {
                if (aeth_cache_add(cache, p->rgb, p->rgb_bytes, (uint32_t)p->width, (uint32_t)p->height)) return -2;
            }
        }
        off += sizeof h + h.bytes;
    }
    return off == stream->size ? frames : -3;
}

static void print_metrics(const char *name, const uint8_t *a, const uint8_t *b, size_t bytes, uint32_t w, uint32_t h, FILE *log) {
    double mae = 0, exact = 0; double psnr = aeth_metric_psnr(a, b, bytes, &mae, &exact);
    double pixel = aeth_metric_pixel_match(a, b, (size_t)w * h);
    int maxd = 0; size_t diff = 0;
    for (size_t i = 0; i < bytes; ++i) { int d = (int)a[i] - (int)b[i]; if (d < 0) d = -d; if (d > maxd) maxd = d; if (d) diff++; }
    fprintf(log, "%s frames=1 width=%u height=%u psnr_db=%.9f mae=%.12f pixel_match_percent=%.9f channel_match_percent=%.9f max_abs_diff=%d differing_channels=%llu\n",
            name, w, h, psnr, mae, pixel, exact, maxd, (unsigned long long)diff);
    printf("%s: PSNR=%.9f dB MAE=%.12f pixel_match=%.9f%% max_abs_diff=%d\n", name, psnr, mae, pixel, maxd);
}

int aeth_run_selftest(const wchar_t *out_dir) {
    CreateDirectoryW(out_dir, NULL);
    wchar_t dir[512]; exe_dir(dir, 512);
    wchar_t refpath[700]; reference_path(dir, refpath, 700, L"ref_cube_320x240.ppm");
    uint8_t *ref = NULL; int rw = 0, rh = 0;
    int rc = aeth_read_ppm(refpath, &ref, &rw, &rh);
    if (rc || rw != 320 || rh != 240) { printf("SELFTEST FAIL cannot read independent cube reference PPM (%d) at %ls\n", rc, refpath); return 1; }
    FILE *log = NULL; wchar_t logpath[640]; join_path(logpath, 640, out_dir, L"selftest_result.txt"); _wfopen_s(&log, logpath, L"wb");
    FILE *lf = log ? log : stdout;
    fprintf(lf, "AETHER native C11 GPU selftest: %s\n", aether_core_version_string());
    printf("AETHER native C11 GPU selftest: %s\n", aether_core_version_string());
    AethBytes first = {0}, all = {0}, yuv = {0};
    if (aeth_program_build_cube(&first, 320, 240, 1) || aeth_program_build_cube(&all, 320, 240, 12) || aeth_program_build_yuv_probe(&yuv, 96, 64)) { printf("SELFTEST FAIL program builder\n"); return 2; }
    AethPipeline p; aeth_pipeline_init(&p);
    AethBytes all_stream_copy = {0}; aeth_bytes_reserve(&all_stream_copy, all.size); memcpy(all_stream_copy.data, all.data, all.size); all_stream_copy.size = all.size;
    int frames = collect_stream(&p, &first, NULL, 0);
    if (frames != 1 || p.last_draw_status != 0) { printf("SELFTEST FAIL first frame (%d, %d, %s)\n", frames, p.last_draw_status, p.error); return 3; }
    uint64_t first_hash = aeth_pipeline_hash(p.rgb, p.rgb_bytes);
    wchar_t ppmpath[640]; join_path(ppmpath, 640, out_dir, L"cube_frame00.ppm"); aeth_write_ppm(ppmpath, p.rgb, p.width, p.height);
    print_metrics("CUBE_C11_VS_NUMPY_FP64_REFERENCE", p.rgb, ref, p.rgb_bytes, 320, 240, lf);
    /* GDI presentation into a hidden native STATIC window; no desktop capture involved. */
    int gdi_rows = 0;
    HWND hwnd = CreateWindowExW(0, L"STATIC", L"AETHER native GDI selftest", 0, 900, 900, 96, 64, NULL, NULL, GetModuleHandleW(NULL), NULL);
    if (hwnd) { gdi_rows = aether_gdi_present(hwnd, p.rgb, 320, 240, 0, 0, 96, 64); DestroyWindow(hwnd); }
    printf("GDI_PRESENT hidden native window rows=%d (expected > 0)\n", gdi_rows);
    fprintf(lf, "GDI_PRESENT hidden_native_window rows=%d expected_positive=%d\n", gdi_rows, gdi_rows > 0);
    /* Execute the full 12-frame binary stream into the heap cache. */
    aeth_pipeline_reset(&p);
    AethCache cache; aeth_cache_init(&cache, 32u * 1024u * 1024u);
    frames = collect_stream(&p, &all, &cache, 1);
    if (frames != 12 || cache.frame_count != 12 || p.draw_calls != 12 || p.presented_frames != 12) { printf("SELFTEST FAIL stream cache frames=%d cache=%u draws=%u presents=%u err=%s\n", frames, cache.frame_count, p.draw_calls, p.presented_frames, p.error); return 4; }
    uint64_t run1_hash = aeth_pipeline_hash(p.rgb, p.rgb_bytes);
    AethPipeline p2; aeth_pipeline_init(&p2); AethBytes copy2 = {0}; aeth_bytes_reserve(&copy2, all_stream_copy.size); memcpy(copy2.data, all_stream_copy.data, all_stream_copy.size); copy2.size = all_stream_copy.size;
    frames = collect_stream(&p2, &copy2, NULL, 0);
    uint64_t run2_hash = aeth_pipeline_hash(p2.rgb, p2.rgb_bytes);
    double det_psnr = aeth_metric_psnr(p.rgb, p2.rgb, p.rgb_bytes, NULL, NULL);
    double det_mae = 0; aeth_metric_psnr(p.rgb, p2.rgb, p.rgb_bytes, &det_mae, NULL);
    printf("DETERMINISM run1_hash=%016llx run2_hash=%016llx identical=%d frames=%u draws_total=%u presents=%u\n", (unsigned long long)run1_hash, (unsigned long long)run2_hash, run1_hash == run2_hash && frames == 12, cache.frame_count, p.draw_calls, p.presented_frames);
    fprintf(lf, "DETERMINISM run1_hash=%016llx run2_hash=%016llx identical=%d frames=%u draws=%u presents=%u mae=%.12f\n", (unsigned long long)run1_hash, (unsigned long long)run2_hash, run1_hash == run2_hash && frames == 12, cache.frame_count, p.draw_calls, p.presented_frames, det_mae);
    fprintf(lf, "DETERMINISM_METRICS psnr_db=%.9f mae=%.12f pixel_match_percent=%.9f\n", det_psnr, det_mae, aeth_metric_pixel_match(p.rgb, p2.rgb, 320u * 240u));
    char cerr[160] = {0};
    if (aeth_cache_validate(&cache, cerr, sizeof cerr)) { printf("SELFTEST FAIL cache validate: %s\n", cerr); return 5; }
    aeth_cache_print_metrics(&cache);
    AethCache tiny; aeth_cache_init(&tiny, 65536); int quota_rc = aeth_cache_add(&tiny, p.rgb, p.rgb_bytes, 320, 240);
    printf("HEAP_QUOTA configured=%llu required_frame=%llu add_result=%d rejected=%d heap_used_after=%llu\n", (unsigned long long)tiny.heap_limit, (unsigned long long)p.rgb_bytes, quota_rc, quota_rc == -4, (unsigned long long)tiny.heap_used);
    fprintf(lf, "HEAP_QUOTA configured=%llu required_frame=%llu add_result=%d rejected=%d heap_used_after=%llu\n", (unsigned long long)tiny.heap_limit, (unsigned long long)p.rgb_bytes, quota_rc, quota_rc == -4, (unsigned long long)tiny.heap_used);
    aeth_cache_free(&tiny);
    wchar_t aethpath[640]; join_path(aethpath, 640, out_dir, L"cube_12frames.aeth");
    if (aeth_cache_save(&cache, aethpath, cerr, sizeof cerr)) { printf("SELFTEST FAIL cache save: %s\n", cerr); return 6; }
    AethCache loaded; aeth_cache_init(&loaded, 32u * 1024u * 1024u);
    if (aeth_cache_load(&loaded, aethpath, cerr, sizeof cerr)) { printf("SELFTEST FAIL cache load: %s\n", cerr); return 7; }
    int eq = loaded.frame_count == 12;
    for (uint32_t i = 0; eq && i < 12; ++i) eq = memcmp(loaded.frames[i], cache.frames[i], cache.frame_bytes) == 0;
    printf(".AETH_RELOAD frame_count=%u width=%u height=%u heap_used=%llu all_frames_equal=%d\n", loaded.frame_count, loaded.width, loaded.height, (unsigned long long)loaded.heap_used, eq);
    fprintf(lf, ".AETH_RELOAD frame_count=%u width=%u height=%u heap_used=%llu all_frames_equal=%d\n", loaded.frame_count, loaded.width, loaded.height, (unsigned long long)loaded.heap_used, eq);
    AethCache limited; aeth_cache_init(&limited, 100000); int limrc = aeth_cache_load(&limited, aethpath, cerr, sizeof cerr); printf(".AETH_LOAD_QUOTA limit=100000 payload=%llu rejected=%d\n", (unsigned long long)(cache.frame_bytes * 12u), limrc != 0);
    /* YUV444 BT.709 tile kernel through the same binary command stream. */
    aeth_pipeline_reset(&p); frames = collect_stream(&p, &yuv, NULL, 0); aeth_pipeline_reset(&p2);
    uint8_t *yref = NULL; int yw = 0, yh = 0; wchar_t ypath[700]; reference_path(dir, ypath, 700, L"ref_yuv_probe_96x64.ppm");
    int yrrc = aeth_read_ppm(ypath, &yref, &yw, &yh);
    if (frames != 1 || p.yuv_frames != 1 || p.width != 96 || p.height != 64 || yrrc || yw != 96 || yh != 64) { printf("SELFTEST FAIL YUV frames=%d yuv_frames=%u width=%d height=%d err=%s refpath=%ls readrc=%d rw=%d rh=%d\n", frames, p.yuv_frames, p.width, p.height, p.error, ypath, yrrc, yw, yh); return 8; }
    print_metrics("YUV444_BT709_C11_VS_NUMPY_FP64_REFERENCE", p.rgb, yref, p.rgb_bytes, 96, 64, lf);
    wchar_t yuvout[640]; join_path(yuvout, 640, out_dir, L"yuv_probe.ppm"); aeth_write_ppm(yuvout, p.rgb, 96, 64);
    fflush(lf); if (log) fclose(log);
    int ok = gdi_rows > 0 && eq && run1_hash == run2_hash && det_mae == 0.0 && quota_rc == -4 && limrc != 0;
    printf("SELFTEST %s (results written to %ls)\n", ok ? "PASS" : "FAIL", logpath);
    free(ref); free(yref); aeth_bytes_free(&first); aeth_bytes_free(&all); aeth_bytes_free(&all_stream_copy); aeth_bytes_free(&copy2); aeth_bytes_free(&yuv);
    aeth_cache_free(&cache); aeth_cache_free(&loaded); aeth_cache_free(&limited); aeth_pipeline_reset(&p); aeth_pipeline_reset(&p2);
    return ok ? 0 : 9;
}

int aeth_run_ai_selftest(const wchar_t *out_dir, int requests, int concurrency) {
    CreateDirectoryW(out_dir, NULL);
    AethAiConfig cfg; char err[200] = {0};
    if (aeth_ai_load_config(&cfg, err, sizeof err)) { printf("AI_SELFTEST FAIL config: %s\n", err); return 1; }
    cfg.concurrency = concurrency; cfg.max_retries = 2;
    AethAiResult *results = (AethAiResult*)calloc((size_t)requests, sizeof(AethAiResult));
    if (!results) return 2;
    AethAiStats stats; if (aeth_ai_run_batch(&cfg, requests, results, &stats)) { printf("AI_SELFTEST FAIL batch setup\n"); free(results); return 3; }
    wchar_t path[800]; join_path(path, 800, out_dir, L"ai_selftest_result.txt"); FILE *f = NULL; _wfopen_s(&f, path, L"wb");
    if (!f) f = stdout;
    fprintf(f, "gateway=%s model=%s key_source=%s dpapi_required_if_no_env=yes\n", cfg.base_url, cfg.model, getenv("AETHER_API_KEY") ? "process_environment_temporary" : "Windows_DPAPI_blob");
    fprintf(f, "requests=%d succeeded=%d failed=%d concurrency_requested=%d concurrency_effective=%d max_active=%d total_attempts=%d elapsed_ms=%.3f prompt_tokens=%llu completion_tokens=%llu total_tokens=%llu\n", stats.requested, stats.succeeded, stats.failed, concurrency, stats.concurrency, stats.max_active, stats.total_attempts, stats.elapsed_ms, stats.prompt_tokens, stats.completion_tokens, stats.total_tokens);
    printf("AI_SELFTEST requests=%d succeeded=%d failed=%d concurrency=%d max_active=%d elapsed_ms=%.1f total_tokens=%llu\n", stats.requested, stats.succeeded, stats.failed, stats.concurrency, stats.max_active, stats.elapsed_ms, stats.total_tokens);
    for (int i = 0; i < requests; ++i) {
        fprintf(f, "request[%d] ok=%d http=%d attempts=%d latency_ms=%.3f tokens=%llu tool=%s shading=%s parsed(vertex=%d triangle=%d lights=%d gamma=%d cull=%d) error=%s\n", i, results[i].ok, results[i].http_status, results[i].attempts, results[i].latency_ms, results[i].total_tokens, results[i].tool, results[i].shading, results[i].vertex_count, results[i].triangle_count, results[i].light_count, results[i].gamma_mode, results[i].cull_mode, results[i].error);
    }
    if (f != stdout) fclose(f);
    SecureZeroMemory(cfg.api_key, sizeof cfg.api_key);
    int ok = stats.succeeded == requests && stats.failed == 0 && stats.max_active >= 1 && stats.max_active <= stats.concurrency;
    free(results);
    printf("AI_SELFTEST %s (results written to %ls)\n", ok ? "PASS" : "FAIL", path);
    return ok ? 0 : 4;
}
