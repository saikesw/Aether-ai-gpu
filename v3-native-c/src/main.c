#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "aeth_selftest.h"
#include "win32_ui.h"
#include "pipe_server.h"

static int wcontains(const wchar_t *a, const wchar_t *b) { return wcscmp(a, b) == 0; }

int wmain(int argc, wchar_t **argv) {
    const wchar_t *out = L"acceptance";
    int requests = 5, concurrency = 5;
    int mode = 0; /* 0 UI, 1 selftest, 2 ai selftest, 3 store key, 4 pipe server, 5 overlay selftest, 6 UI snapshot */
    const wchar_t *ppm = L"acceptance\\pipe_received.ppm", *aeth = L"acceptance\\pipe_received.aeth", *bmp = L"acceptance\\native_ui.bmp";
    for (int i = 1; i < argc; ++i) {
        if (wcontains(argv[i], L"--selftest")) mode = 1;
        else if (wcontains(argv[i], L"--ai-selftest")) mode = 2;
        else if (wcontains(argv[i], L"--store-key")) mode = 3;
        else if (wcontains(argv[i], L"--pipe-server")) mode = 4;
        else if (wcontains(argv[i], L"--overlay-selftest")) mode = 5;
        else if (wcontains(argv[i], L"--ui-snapshot")) mode = 6;
        else if (wcontains(argv[i], L"--ui")) mode = 0;
        else if (wcontains(argv[i], L"--out-dir") && i + 1 < argc) out = argv[++i];
        else if (wcontains(argv[i], L"--requests") && i + 1 < argc) requests = _wtoi(argv[++i]);
        else if (wcontains(argv[i], L"--concurrency") && i + 1 < argc) concurrency = _wtoi(argv[++i]);
        else if (wcontains(argv[i], L"--out") && i + 1 < argc) ppm = argv[++i];
        else if (wcontains(argv[i], L"--aeth") && i + 1 < argc) aeth = argv[++i];
        else if (wcontains(argv[i], L"--bmp") && i + 1 < argc) bmp = argv[++i];
    }
    if (mode == 1) return aeth_run_selftest(out);
    if (mode == 2) {
        if (requests < 1 || requests > 1000 || concurrency < 1 || concurrency > 100) { printf("requests must be 1..1000 and concurrency 1..100\n"); return 2; }
        return aeth_run_ai_selftest(out, requests, concurrency);
    }
    if (mode == 3) {
        char key[AETH_KEY_MAX]; DWORD n = GetEnvironmentVariableA("AETHER_API_KEY", key, AETH_KEY_MAX);
        char err[200] = {0}; wchar_t path[600];
        if (n == 0 || n >= AETH_KEY_MAX) { printf("--store-key needs the key temporarily in AETHER_API_KEY; it is never echoed or logged\n"); return 2; }
        if (aeth_default_key_path(path, 600) || aeth_secret_save(path, key, err, sizeof err)) { SecureZeroMemory(key, sizeof key); printf("DPAPI save failed: %s (path=%ls)\n", err, path); return 1; }
        SecureZeroMemory(key, sizeof key);
        printf("DPAPI key stored at %ls (CryptProtectData, current Windows user)\n", path);
        return 0;
    }
    if (mode == 4) { CreateDirectoryW(out, NULL); return aeth_serve_pipe_once(ppm, aeth, 64u * 1024u * 1024u); }
    if (mode == 5) return aeth_ui_overlay_selftest(GetModuleHandleW(NULL), out);
    if (mode == 6) return aeth_ui_snapshot(GetModuleHandleW(NULL), bmp, out);
    return aeth_ui_run(GetModuleHandleW(NULL), out);
}
