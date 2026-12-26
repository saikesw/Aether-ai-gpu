#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "win32_ui.h"
#include "overlay.h"
#include "aeth_ai.h"
#include "aether_protocol.h"
#include "aether_pipeline.h"
#include "aeth_program.h"
#include "aeth_cache.h"
#include "aether_gpu_core.h"

#define UI_CLASS L"AetherNativeGpuUIWnd"
#define ID_RENDER 101
#define ID_AI 102
#define ID_SAVE 103
#define ID_AUTH 104
#define ID_RELEASE 105
#define UI_TIMER 1
#define PREVIEW_X 20
#define PREVIEW_Y 132
#define PREVIEW_W 880
#define PREVIEW_H 500

typedef struct {
    HWND main, render_btn, ai_btn, save_btn, auth_btn, release_btn, status, detail;
    AethOverlay overlay;
    AethCache cache;
    uint8_t *frame; int frame_w, frame_h, frame_index;
    HFONT font, bold, mono;
    HBRUSH bg;
    wchar_t outdir[512];
    volatile LONG ai_running;
    int ai_ok, ai_tokens, ai_prompt, ai_completion, ai_vertex, ai_triangle, ai_lights, ai_gamma, ai_cull, ai_http, ai_attempts;
    char ai_tool[64], ai_shading[32], ai_error[160], ai_model[160];
    double ai_ms;
} UiState;
static UiState g_ui;

static void ui_status(const wchar_t *text) { SetWindowTextW(g_ui.status, text); }
static void ui_detail(const wchar_t *text) { SetWindowTextW(g_ui.detail, text); }

static void set_font(HWND w, HFONT f) { SendMessageW(w, WM_SETFONT, (WPARAM)f, TRUE); }
static HWND mk(const wchar_t *cls, const wchar_t *text, DWORD style, int x, int y, int w, int h, int id, HFONT f) {
    HWND c = CreateWindowExW(0, cls, text, style | WS_CHILD | WS_VISIBLE, x, y, w, h, g_ui.main, (HMENU)(INT_PTR)id, GetModuleHandleW(NULL), NULL);
    if (c && f) set_font(c, f);
    return c;
}

static int run_stream_into_cache(AethPipeline *p, AethBytes *stream, AethCache *cache) {
    size_t off = 0; int frames = 0;
    while (off + sizeof(AethPacketHeader) <= stream->size) {
        AethPacketHeader h; memcpy(&h, stream->data + off, sizeof h);
        if (aeth_pipeline_apply(p, stream->data + off, sizeof h + h.bytes)) return -1;
        if (h.type == CMD_PRESENT) {
            frames++;
            if (cache && aeth_cache_add(cache, p->rgb, p->rgb_bytes, (uint32_t)p->width, (uint32_t)p->height)) return -2;
        }
        off += sizeof h + h.bytes;
    }
    return frames;
}

static void ui_render_builtin(UiState *u) {
    if (InterlockedCompareExchange(&u->ai_running, 0, 0)) return;
    AethBytes stream = {0};
    if (aeth_program_build_cube(&stream, 320, 240, 12)) { ui_status(L"Program builder failed"); return; }
    aeth_cache_free(&u->cache); aeth_cache_init(&u->cache, 32u * 1024u * 1024u); u->cache.fps_milli = 6000;
    AethPipeline p; aeth_pipeline_init(&p);
    int frames = run_stream_into_cache(&p, &stream, &u->cache);
    aeth_bytes_free(&stream);
    if (frames != 12 || u->cache.frame_count != 12) { ui_status(L"Builtin deterministic render failed"); aeth_pipeline_reset(&p); return; }
    free(u->frame); u->frame = (uint8_t*)malloc(u->cache.frame_bytes); if (u->frame) memcpy(u->frame, u->cache.frames[0], u->cache.frame_bytes);
    u->frame_w = 320; u->frame_h = 240; u->frame_index = 0;
    wchar_t msg[300]; _snwprintf_s(msg, 300, _TRUNCATE, L"Builtin 3D rendered: 12 frames, 12 DRAW_INDEXED, 12 PRESENT · heap %llu / %llu bytes", (unsigned long long)u->cache.heap_used, (unsigned long long)u->cache.heap_limit); ui_status(msg);
    _snwprintf_s(msg, 300, _TRUNCATE, L"C11 core 2.0.0 x64 · FNV1a(last)=%016llx · GDI software present · overlay only on manual grant", (unsigned long long)aeth_pipeline_hash(p.rgb, p.rgb_bytes)); ui_detail(msg);
    aeth_overlay_deliver(&u->overlay, u->frame, u->frame_w, u->frame_h, 0);
    aeth_pipeline_reset(&p);
    InvalidateRect(u->main, NULL, FALSE); UpdateWindow(u->main);
}

typedef struct { UiState *u; } AiJob;
static DWORD WINAPI ui_ai_worker(LPVOID arg) {
    UiState *u = ((AiJob*)arg)->u; AiJob *job = (AiJob*)arg;
    AethAiConfig cfg; char err[200] = {0}; AethAiResult *r = (AethAiResult*)calloc(1, sizeof(AethAiResult)); AethAiStats stats;
    u->ai_ok = 0; u->ai_error[0] = 0; u->ai_model[0] = 0; u->ai_tool[0] = 0; u->ai_shading[0] = 0; strcpy(u->ai_error, "");
    if (!r) snprintf(u->ai_error, sizeof u->ai_error, "allocation failed");
    else if (aeth_ai_load_config(&cfg, err, sizeof err)) snprintf(u->ai_error, sizeof u->ai_error, "%s", err);
    else {
        cfg.concurrency = 1; cfg.max_retries = 2;
        strncpy(u->ai_model, cfg.model, sizeof u->ai_model - 1);
        if (aeth_ai_run_batch(&cfg, 1, r, &stats)) snprintf(u->ai_error, sizeof u->ai_error, "native AI thread setup failed");
        else {
            u->ai_ok = r->ok; u->ai_tokens = (int)r->total_tokens; u->ai_prompt = (int)r->prompt_tokens; u->ai_completion = (int)r->completion_tokens;
            u->ai_vertex = r->vertex_count; u->ai_triangle = r->triangle_count; u->ai_lights = r->light_count; u->ai_gamma = r->gamma_mode; u->ai_cull = r->cull_mode;
            u->ai_http = r->http_status; u->ai_attempts = r->attempts; u->ai_ms = r->latency_ms;
            strncpy(u->ai_tool, r->tool, sizeof u->ai_tool - 1); strncpy(u->ai_shading, r->shading, sizeof u->ai_shading - 1);
            if (!r->ok) snprintf(u->ai_error, sizeof u->ai_error, "%s", r->error);
        }
        SecureZeroMemory(cfg.api_key, sizeof cfg.api_key);
    }
    free(r); free(job);
    InterlockedExchange(&u->ai_running, 0);
    PostMessageW(u->main, WM_AETH_AI_DONE, 0, 0);
    return 0;
}

static void ui_start_ai(UiState *u) {
    if (InterlockedCompareExchange(&u->ai_running, 1, 0)) return;
    ui_status(L"Native WinHTTP AI verification running on a background Win32 thread...");
    AiJob *job = (AiJob*)malloc(sizeof(AiJob)); if (!job) { InterlockedExchange(&u->ai_running, 0); return; }
    job->u = u; HANDLE th = CreateThread(NULL, 0, ui_ai_worker, job, 0, NULL);
    if (th) CloseHandle(th); else { free(job); InterlockedExchange(&u->ai_running, 0); }
}

static void ui_save(UiState *u) {
    wchar_t path[700]; _snwprintf_s(path, 700, _TRUNCATE, L"%ls\\native_ui_12frames.aeth", u->outdir);
    char err[160] = {0};
    if (aeth_cache_save(&u->cache, path, err, sizeof err)) { ui_status(L"Save .aeth failed"); return; }
    wchar_t msg[300]; _snwprintf_s(msg, 300, _TRUNCATE, L"Saved %ls · %u frames · %llu heap bytes · verified .aeth header/index/payload", path, u->cache.frame_count, (unsigned long long)u->cache.heap_used); ui_status(msg);
}

static void ui_overlay_changed(UiState *u) {
    int active = aeth_overlay_active(&u->overlay);
    SetWindowTextW(u->auth_btn, active ? L"Revoke authorization" : L"Authorize overlay");
    if (active) {
        RECT r = u->overlay.region; wchar_t msg[300];
        _snwprintf_s(msg, 300, _TRUNCATE, L"Authorized overlay (%ld,%ld,%ldx%ld) · cache frame deliveries=%u · mouse-transparent topmost tool window · minimize returns control", r.left, r.top, r.right - r.left, r.bottom - r.top, u->overlay.deliveries);
        ui_status(msg); SetTimer(u->main, UI_TIMER, 140, NULL);
    } else { KillTimer(u->main, UI_TIMER); ui_status(L"Overlay released / not authorized: real desktop GPU remains in control. Restore never re-grants."); }
    InvalidateRect(u->main, NULL, FALSE);
}

static LRESULT CALLBACK ui_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    UiState *u = &g_ui;
    switch (msg) {
    case WM_CREATE: return 0;
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps; HDC hdc = BeginPaint(hwnd, &ps);
        RECT rc; GetClientRect(hwnd, &rc); HBRUSH b = CreateSolidBrush(RGB(5, 12, 23)); FillRect(hdc, &rc, b); DeleteObject(b);
        RECT panel = {PREVIEW_X - 2, PREVIEW_Y - 2, PREVIEW_X + PREVIEW_W + 2, PREVIEW_Y + PREVIEW_H + 2};
        HBRUSH border = CreateSolidBrush(RGB(42, 79, 108)); FrameRect(hdc, &panel, border); DeleteObject(border);
        if (u->frame) aether_gdi_present(hwnd, u->frame, u->frame_w, u->frame_h, PREVIEW_X, PREVIEW_Y, PREVIEW_W, PREVIEW_H);
        EndPaint(hwnd, &ps); return 0;
    }
    case WM_COMMAND:
        switch (LOWORD(wp)) {
        case ID_RENDER: ui_render_builtin(u); return 0;
        case ID_AI: ui_start_ai(u); return 0;
        case ID_SAVE: ui_save(u); return 0;
        case ID_AUTH:
            if (aeth_overlay_active(&u->overlay)) aeth_overlay_release(&u->overlay, L"user revoke");
            else { int r = aeth_overlay_request_selection(&u->overlay); if (r) ui_status(r == -1 ? L"Render or load a cached frame before manual authorization" : L"Authorization request could not start (minimized or already active)"); else ui_status(L"Manual region selector open: drag a rectangle inside work area, then click again or press Enter; Esc cancels"); }
            return 0;
        case ID_RELEASE: aeth_overlay_release(&u->overlay, L"user release"); ui_status(L"Overlay hidden; real desktop GPU owns the screen. Restore never re-grants."); return 0;
        }
        break;
    case WM_SIZE:
        if (wp == SIZE_MINIMIZED) { aeth_overlay_release(&u->overlay, L"SIZE_MINIMIZED immediate release"); ui_status(L"Main minimized: overlay immediately revoked and hidden by WM_SIZE guard"); }
        return 0;
    case WM_TIMER:
        if (wp == UI_TIMER && aeth_overlay_active(&u->overlay) && u->cache.frame_count > 0) {
            u->frame_index = (u->frame_index + 1) % (int)u->cache.frame_count;
            if (u->frame) memcpy(u->frame, u->cache.frames[u->frame_index], u->cache.frame_bytes);
            aeth_overlay_deliver(&u->overlay, u->frame, u->frame_w, u->frame_h, u->frame_index);
            InvalidateRect(u->main, NULL, FALSE);
        }
        return 0;
    case WM_AETH_OVERLAY_CHANGED: ui_overlay_changed(u); return 0;
    case WM_AETH_AI_DONE: {
        if (u->ai_ok) { wchar_t msg[500]; _snwprintf_s(msg, 500, _TRUNCATE, L"AI OK · WinHTTP %d · %.0f ms · %d try · tokens %d (%d+%d) · parsed %dv %dt %dl gamma%d cull%d %hs", u->ai_http, u->ai_ms, u->ai_attempts, u->ai_tokens, u->ai_prompt, u->ai_completion, u->ai_vertex, u->ai_triangle, u->ai_lights, u->ai_gamma, u->ai_cull, u->ai_shading); ui_status(msg); }
        else { wchar_t msg[500]; _snwprintf_s(msg, 500, _TRUNCATE, L"AI verification failed: HTTP %d · %hs · model=%hs", u->ai_http, u->ai_error, u->ai_model); ui_status(msg); }
        return 0;
    }
    case WM_DESTROY: KillTimer(hwnd, UI_TIMER); aeth_overlay_shutdown(&u->overlay); PostQuitMessage(0); return 0;
    }
    return DefWindowProcW(hwnd, msg, wp, lp);
}

static void register_ui(HINSTANCE hi) {
    WNDCLASSW wc; memset(&wc, 0, sizeof wc); wc.hInstance = hi; wc.lpfnWndProc = ui_proc; wc.lpszClassName = UI_CLASS; wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.hIcon = LoadIcon(NULL, IDI_APPLICATION); RegisterClassW(&wc);
}

static int create_ui(HINSTANCE hi, int show) {
    memset(&g_ui, 0, sizeof g_ui); aeth_cache_init(&g_ui.cache, 32u * 1024u * 1024u);
    register_ui(hi);
    g_ui.main = CreateWindowExW(0, UI_CLASS, L"AETHER Native C11 Virtual GPU · Win32 UI", WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | WS_MINIMIZEBOX | WS_VISIBLE * show, 40, 20, 940, 720, NULL, NULL, hi, NULL);
    if (!g_ui.main) return -1;
    g_ui.bg = CreateSolidBrush(RGB(5, 12, 23));
    g_ui.font = CreateFontW(-16, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
    g_ui.bold = CreateFontW(-23, 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
    g_ui.mono = CreateFontW(-13, 0, 0, 0, FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, FIXED_PITCH, L"Consolas");
    HWND title = mk(L"STATIC", L"AETHER  /  NATIVE C11 GPU  ·  DETERMINISTIC SOFTWARE PIPELINE", SS_LEFT, 20, 14, 892, 34, 0, g_ui.bold);
    (void)title;
    g_ui.status = mk(L"STATIC", L"Ready. Click Render 3D to execute the binary command stream through the C11 core.", SS_LEFT, 20, 48, 890, 24, 0, g_ui.font);
    g_ui.render_btn = mk(L"BUTTON", L"Render builtin 3D", BS_PUSHBUTTON, 20, 82, 160, 34, ID_RENDER, g_ui.font);
    g_ui.ai_btn = mk(L"BUTTON", L"AI verify (WinHTTP)", BS_PUSHBUTTON, 190, 82, 170, 34, ID_AI, g_ui.font);
    g_ui.save_btn = mk(L"BUTTON", L"Save .aeth cache", BS_PUSHBUTTON, 370, 82, 150, 34, ID_SAVE, g_ui.font);
    g_ui.auth_btn = mk(L"BUTTON", L"Authorize overlay", BS_PUSHBUTTON, 540, 82, 170, 34, ID_AUTH, g_ui.font);
    g_ui.release_btn = mk(L"BUTTON", L"Return to desktop GPU", BS_PUSHBUTTON, 720, 82, 180, 34, ID_RELEASE, g_ui.font);
    g_ui.detail = mk(L"STATIC", L"Native pipe: \\\\.\\pipe\\aether_gpu_ipc · GDI software present · DPAPI current-user key", SS_LEFT, 20, 648, 890, 24, 0, g_ui.mono);
    aeth_overlay_init(&g_ui.overlay, g_ui.main);
    return 0;
}

static void pump(DWORD ms) {
    DWORD end = GetTickCount() + ms;
    MSG m; while (GetTickCount() < end) { while (PeekMessageW(&m, NULL, 0, 0, PM_REMOVE)) { TranslateMessage(&m); DispatchMessageW(&m); } Sleep(5); }
}

static void save_window_bmp(HWND hwnd, const wchar_t *path) {
    RECT rc; GetWindowRect(hwnd, &rc); int w = rc.right - rc.left, h = rc.bottom - rc.top;
    HDC screen = GetDC(hwnd), mem = CreateCompatibleDC(screen);
    HBITMAP bm = CreateCompatibleBitmap(screen, w, h); HGDIOBJ old = SelectObject(mem, bm);
    BOOL ok = PrintWindow(hwnd, mem, 0); /* classic GDI window: flag 0 paints from WM_PRINT/WM_PAINT without DWM surface weirdness */
    BITMAPINFO bi; memset(&bi, 0, sizeof bi); bi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER); bi.bmiHeader.biWidth = w; bi.bmiHeader.biHeight = -h; bi.bmiHeader.biPlanes = 1; bi.bmiHeader.biBitCount = 32; bi.bmiHeader.biCompression = BI_RGB;
    size_t image = (size_t)w * (size_t)h * 4u; uint8_t *bits = (uint8_t*)malloc(image);
    if (ok && bits && GetDIBits(mem, bm, 0, (UINT)h, bits, &bi, DIB_RGB_COLORS) == h) {
        BITMAPFILEHEADER fh; memset(&fh, 0, sizeof fh); fh.bfType = 0x4D42; fh.bfOffBits = sizeof fh + sizeof bi.bmiHeader; fh.bfSize = (DWORD)(fh.bfOffBits + image);
        FILE *f = NULL; if (!_wfopen_s(&f, path, L"wb") && f) { fwrite(&fh, sizeof fh, 1, f); fwrite(&bi.bmiHeader, sizeof bi.bmiHeader, 1, f); fwrite(bits, 1, image, f); fclose(f); }
    }
    free(bits); SelectObject(mem, old); DeleteObject(bm); DeleteDC(mem); ReleaseDC(hwnd, screen);
}

int aeth_ui_run(HINSTANCE hi, const wchar_t *out_dir) {
    if (create_ui(hi, 1)) return 1;
    wcsncpy(g_ui.outdir, out_dir && out_dir[0] ? out_dir : L"acceptance", 511); CreateDirectoryW(g_ui.outdir, NULL);
    MSG msg; while (GetMessageW(&msg, NULL, 0, 0) > 0) { TranslateMessage(&msg); DispatchMessageW(&msg); }
    free(g_ui.frame); aeth_cache_free(&g_ui.cache);
    if (g_ui.font) DeleteObject(g_ui.font); if (g_ui.bold) DeleteObject(g_ui.bold); if (g_ui.mono) DeleteObject(g_ui.mono); if (g_ui.bg) DeleteObject(g_ui.bg);
    return 0;
}

int aeth_ui_snapshot(HINSTANCE hi, const wchar_t *bmp_path, const wchar_t *out_dir) {
    if (create_ui(hi, 1)) return 1;
    wcsncpy(g_ui.outdir, out_dir && out_dir[0] ? out_dir : L"acceptance", 511); CreateDirectoryW(g_ui.outdir, NULL);
    ShowWindow(g_ui.main, SW_SHOW); UpdateWindow(g_ui.main); pump(150);
    ui_render_builtin(&g_ui); pump(350);
    if (getenv("AETH_UI_RUN_AI")) {
        /* Optional live UI button-path test: same worker as clicking "AI verify (WinHTTP)". */
        ui_start_ai(&g_ui);
        for (int i = 0; i < 250 && InterlockedCompareExchange(&g_ui.ai_running, 0, 0); ++i) pump(100);
        pump(120);
    }
    save_window_bmp(g_ui.main, bmp_path);
    DestroyWindow(g_ui.main); pump(60);
    free(g_ui.frame); aeth_cache_free(&g_ui.cache);
    if (g_ui.font) DeleteObject(g_ui.font); if (g_ui.bold) DeleteObject(g_ui.bold); if (g_ui.mono) DeleteObject(g_ui.mono); if (g_ui.bg) DeleteObject(g_ui.bg);
    return 0;
}

int aeth_ui_overlay_selftest(HINSTANCE hi, const wchar_t *out_dir) {
    CreateDirectoryW(out_dir, NULL);
    if (create_ui(hi, 1)) return 1;
    ShowWindow(g_ui.main, SW_SHOW); UpdateWindow(g_ui.main); pump(180);
    ui_render_builtin(&g_ui);
    int request = aeth_overlay_request_selection(&g_ui.overlay);
    pump(120);
    if (request || !g_ui.overlay.selector) { printf("OVERLAY_SELFTEST FAIL request_selection rc=%d\n", request); return 2; }
    RECT work; SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
    HWND sel = g_ui.overlay.selector; LPARAM p1 = MAKELPARAM(80, 80), p2 = MAKELPARAM(280, 220);
    SendMessageW(sel, WM_LBUTTONDOWN, MK_LBUTTON, p1); SendMessageW(sel, WM_MOUSEMOVE, MK_LBUTTON, p2); SendMessageW(sel, WM_LBUTTONUP, 0, p2); pump(60);
    int preview = g_ui.overlay.pending.right - g_ui.overlay.pending.left;
    SendMessageW(sel, WM_LBUTTONUP, 0, p2); pump(160);
    int active = aeth_overlay_active(&g_ui.overlay);
    HWND ov = g_ui.overlay.overlay; uint32_t style = aeth_overlay_style(&g_ui.overlay);
    RECT got = {0}; if (ov) GetWindowRect(ov, &got);
    RECT expect = {work.left + 80, work.top + 80, work.left + 280, work.top + 220};
    int visible = ov && IsWindowVisible(ov);
    int want = WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
    int style_ok = ((style & want) == want);
    int rect_ok = got.left == expect.left && got.top == expect.top && got.right == expect.right && got.bottom == expect.bottom;
    int minimized = 0, delivery_before = (int)g_ui.overlay.deliveries;
    LARGE_INTEGER freq, t0, t1; QueryPerformanceFrequency(&freq); QueryPerformanceCounter(&t0); t1 = t0;
    if (active) {
        ShowWindow(g_ui.main, SW_MINIMIZE); /* real Win32 minimize; WM_SIZE and the IsIconic guard thread both watch this */
        for (int i = 0; i < 800 && aeth_overlay_active(&g_ui.overlay); ++i) { MSG m; while (PeekMessageW(&m, NULL, 0, 0, PM_REMOVE)) { TranslateMessage(&m); DispatchMessageW(&m); } Sleep(1); }
        QueryPerformanceCounter(&t1);
        minimized = !aeth_overlay_active(&g_ui.overlay) && ov && !IsWindowVisible(ov);
    }
    double release_ms = (double)(t1.QuadPart - t0.QuadPart) * 1000.0 / (double)freq.QuadPart;
    pump(80);
    int restored = 0;
    ShowWindow(g_ui.main, SW_RESTORE); pump(180); restored = aeth_overlay_active(&g_ui.overlay); /* must remain 0: restore never regrants */
    wchar_t path[700]; _snwprintf_s(path, 700, _TRUNCATE, L"%ls\\overlay_selftest_result.txt", out_dir);
    FILE *f = NULL; _wfopen_s(&f, path, L"wb"); if (!f) f = stdout;
    fprintf(f, "manual_selector_request=%d pending_selection_width=%d overlay_active_after_second_click=%d overlay_visible=%d\n", request, preview, active, visible);
    fprintf(f, "overlay_exstyle=0x%08x required_mask=0x%08x style_ok=%d (WS_EX_TRANSPARENT|NOACTIVATE|TOPMOST|TOOLWINDOW)\n", style, (unsigned)want, style_ok);
    fprintf(f, "grant_rect=(%ld,%ld,%ld,%ld) expected=(%ld,%ld,%ld,%ld) rect_ok=%d workarea=(%ld,%ld,%ld,%ld)\n", got.left, got.top, got.right - got.left, got.bottom - got.top, expect.left, expect.top, expect.right - expect.left, expect.bottom - expect.top, rect_ok, work.left, work.top, work.right - work.left, work.bottom - work.top);
    fprintf(f, "frames_delivered_before_minimize=%d\n", delivery_before);
    fprintf(f, "real_ShowWindow_SW_MINIMIZE_release=%d release_ms=%.3f guard_thread_enabled=%d restore_does_not_regrant=%d overlay_active_final=%d\n", minimized, release_ms, g_ui.overlay.guard_thread != NULL, restored == 0, aeth_overlay_active(&g_ui.overlay));
    if (f != stdout) fclose(f);
    printf("OVERLAY_SELFTEST selector=%d pending_w=%d active=%d visible=%d style=0x%08x style_ok=%d rect_ok=%d deliveries=%d minimized_release=%d release_ms=%.3f restore_stays_released=%d\n", request == 0, preview, active, visible, style, style_ok, rect_ok, delivery_before, minimized, release_ms, restored == 0);
    int ok = request == 0 && preview == 200 && active && visible && style_ok && rect_ok && delivery_before >= 1 && minimized && restored == 0;
    printf("OVERLAY_SELFTEST %s (result: %ls)\n", ok ? "PASS" : "FAIL", path);
    DestroyWindow(g_ui.main); pump(60); free(g_ui.frame); aeth_cache_free(&g_ui.cache);
    if (g_ui.font) DeleteObject(g_ui.font); if (g_ui.bold) DeleteObject(g_ui.bold); if (g_ui.mono) DeleteObject(g_ui.mono); if (g_ui.bg) DeleteObject(g_ui.bg);
    return ok ? 0 : 3;
}
