#define _CRT_SECURE_NO_WARNINGS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <winhttp.h>
#include <wincrypt.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "aeth_ai.h"

static void seterr(char *e, int n, const char *m) { if (e && n > 0) { strncpy(e, m, (size_t)n - 1); e[n - 1] = 0; } }

static int utf8_to_wide(const char *s, wchar_t *w, int cap) {
    if (!s || !*s) { if (cap > 0) w[0] = 0; return 0; }
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, w, cap);
    if (n <= 0) return -1;
    return n - 1;
}

int aeth_default_key_path(wchar_t *out, int cap) {
    /* Store the DPAPI blob beside the native app under its own data directory. */
    wchar_t exe[512], dir[600];
    if (!GetModuleFileNameW(NULL, exe, 512)) return -1;
    wchar_t *slash = wcsrchr(exe, L'\\'); if (!slash) return -1; *slash = 0;
    if (_snwprintf_s(dir, 600, _TRUNCATE, L"%ls\\data", exe) < 0) return -1;
    CreateDirectoryW(dir, NULL);
    if (_snwprintf_s(out, (size_t)cap, _TRUNCATE, L"%ls\\api_key.dpapi", dir) < 0) return -1;
    return 0;
}

int aeth_secret_save(const wchar_t *path, const char *utf8_key, char *err, int errcap) {
    if (!utf8_key || !*utf8_key) { seterr(err, errcap, "empty API key; set AETHER_API_KEY first"); return -1; }
    DWORD plain_len = (DWORD)strlen(utf8_key);
    DATA_BLOB in = { plain_len, (BYTE*)utf8_key }, out = { 0, NULL };
    if (!CryptProtectData(&in, L"AETHER native GPU client key", NULL, NULL, NULL, CRYPTPROTECT_UI_FORBIDDEN, &out)) {
        seterr(err, errcap, "CryptProtectData failed"); return -1;
    }
    HANDLE f = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) { LocalFree(out.pbData); seterr(err, errcap, "cannot create DPAPI key file"); return -1; }
    DWORD wrote = 0; BOOL ok = WriteFile(f, out.pbData, out.cbData, &wrote, NULL) && wrote == out.cbData;
    FlushFileBuffers(f); CloseHandle(f); LocalFree(out.pbData);
    if (!ok) { seterr(err, errcap, "cannot write DPAPI key file"); return -1; }
    return 0;
}

int aeth_secret_load(const wchar_t *path, char *utf8_key, int cap, char *err, int errcap) {
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) { seterr(err, errcap, "DPAPI key file is not available"); return -1; }
    LARGE_INTEGER size;
    if (!GetFileSizeEx(f, &size) || size.QuadPart <= 0 || size.QuadPart > 4096) { CloseHandle(f); seterr(err, errcap, "DPAPI key blob size invalid"); return -1; }
    BYTE *blob = (BYTE*)malloc((size_t)size.QuadPart);
    if (!blob) { CloseHandle(f); seterr(err, errcap, "out of memory reading DPAPI blob"); return -1; }
    DWORD got = 0;
    BOOL ok = ReadFile(f, blob, (DWORD)size.QuadPart, &got, NULL) && got == (DWORD)size.QuadPart;
    CloseHandle(f);
    if (!ok) { free(blob); seterr(err, errcap, "cannot read DPAPI key blob"); return -1; }
    DATA_BLOB in = { got, blob }, out = { 0, NULL };
    if (!CryptUnprotectData(&in, NULL, NULL, NULL, NULL, CRYPTPROTECT_UI_FORBIDDEN, &out)) {
        free(blob); seterr(err, errcap, "CryptUnprotectData failed (different Windows user/machine?)"); return -1;
    }
    free(blob);
    if (!out.pbData || out.cbData == 0 || out.cbData >= (DWORD)cap) { if (out.pbData) LocalFree(out.pbData); seterr(err, errcap, "decrypted key size invalid"); return -1; }
    memcpy(utf8_key, out.pbData, out.cbData); utf8_key[out.cbData] = 0; LocalFree(out.pbData);
    return 0;
}

static void copy_env(const char *name, char *dst, int cap, const char *fallback) {
    char buf[512]; DWORD n = GetEnvironmentVariableA(name, buf, 512);
    if (n > 0 && n < 512) { strncpy(dst, buf, (size_t)cap - 1); dst[cap - 1] = 0; }
    else { strncpy(dst, fallback, (size_t)cap - 1); dst[cap - 1] = 0; }
    size_t len = strlen(dst);
    while (len > 0 && (dst[len - 1] == '/' || dst[len - 1] == '\\' || dst[len - 1] == '\r' || dst[len - 1] == '\n')) dst[--len] = 0;
}

int aeth_ai_load_config(AethAiConfig *cfg, char *err, int errcap) {
    memset(cfg, 0, sizeof *cfg);
    copy_env("AETHER_BASE_URL", cfg->base_url, sizeof cfg->base_url, "https://tokenrhythm.studio/v1");
    copy_env("AETHER_MODEL", cfg->model, sizeof cfg->model, "deepseek-v4.1-flash-1214");
    cfg->concurrency = 5; cfg->max_retries = 2; cfg->timeout_ms = 30000;
    DWORD n = GetEnvironmentVariableA("AETHER_API_KEY", cfg->api_key, AETH_KEY_MAX);
    if (n == 0 || n >= AETH_KEY_MAX) {
        wchar_t path[600]; if (aeth_default_key_path(path, 600) || aeth_secret_load(path, cfg->api_key, AETH_KEY_MAX, err, errcap)) {
            if (err && !err[0]) seterr(err, errcap, "no API key in environment or DPAPI store");
            return -1;
        }
    }
    return cfg->api_key[0] ? 0 : -1;
}

/* Escape a UTF-8 string for inclusion in a JSON string literal. */
static int json_escape(const char *s, char *out, int cap) {
    int n = 0;
    for (; *s; ++s) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') { if (n + 2 >= cap) return -1; out[n++] = '\\'; out[n++] = (char)c; }
        else if (c == '\n') { if (n + 2 >= cap) return -1; out[n++] = '\\'; out[n++] = 'n'; }
        else if (c == '\r') { if (n + 2 >= cap) return -1; out[n++] = '\\'; out[n++] = 'r'; }
        else if (c < 0x20) { if (n + 6 >= cap) return -1; n += snprintf(out + n, (size_t)(cap - n), "\\u%04x", c); }
        else { if (n + 1 >= cap) return -1; out[n++] = (char)c; }
    }
    out[n] = 0; return n;
}

static const char *SYSTEM_PROMPT =
    "You are AETHER-DET, a deterministic render-command compiler. Never design art or alter numbers. "
    "Validate the authoritative draw packet and return exactly one compact JSON object, no markdown: "
    "{\"tool\":\"aether.render.draw_frame\",\"frame_index\":0,\"shading\":\"blinn_phong\","
    "\"vertex_count\":24,\"triangle_count\":12,\"light_count\":3,\"gamma_mode\":1,\"cull_mode\":0,\"note\":\"ok\"}";
static const char *USER_PROMPT =
    "AUTHORITATIVE DRAW-CALL PACKET for the native C11 virtual GPU. frame_index=0. "
    "width=320, height=240, gamma_mode=1, cull_mode=0, vertex_count=24, triangle_count=12, index_count=36, "
    "light_count=3, shading=blinn_phong, material ambient=0.14 diffuse=0.82 specular=0.48 shininess=36. "
    "Return the JSON envelope with the same validated numeric counts and flags; note should be a short confirmation.";

static int build_chat_body(const AethAiConfig *cfg, char **body_out, DWORD *bytes_out) {
    int cap = 16384; char *body = (char*)malloc((size_t)cap); char *m = (char*)malloc(512), *k = NULL;
    if (!body || !m) { free(body); free(m); return -1; }
    k = (char*)malloc(8192); if (!k) { free(body); free(m); return -1; }
    int n1 = json_escape(cfg->model, m, 512);
    (void)n1;
    if (json_escape(SYSTEM_PROMPT, k, 4096) < 0) { free(body); free(m); free(k); return -1; }
    char *eu = (char*)malloc(8192); if (!eu) { free(body); free(m); free(k); return -1; }
    if (json_escape(USER_PROMPT, eu, 8192) < 0) { free(eu); free(body); free(m); free(k); return -1; }
    int n = snprintf(body, (size_t)cap,
        "{\"model\":\"%s\",\"messages\":[{\"role\":\"system\",\"content\":\"%s\"},{\"role\":\"user\",\"content\":\"%s\"}],"
        "\"temperature\":0,\"max_tokens\":900,\"response_format\":{\"type\":\"json_object\"},\"stream\":false,\"reasoning_effort\":\"low\"}", m, k, eu);
    free(m); free(k); free(eu);
    if (n <= 0 || n >= cap) { free(body); return -1; }
    *body_out = body; *bytes_out = (DWORD)n; return 0;
}

static int extract_string(const char *raw, const char *key, char *out, int cap) {
    char pat[96]; snprintf(pat, sizeof pat, "\"%s\":", key);
    const char *p = strstr(raw, pat); if (!p) return -1; p += strlen(pat);
    while (*p == ' ' || *p == '\t' || *p == '\r' || *p == '\n') p++;
    if (*p != '"') return -1; p++; int n = 0;
    while (*p && *p != '"') {
        if (*p == '\\') {
            p++; char c = *p++;
            if (!c) return -1;
            if (c == 'n') c = '\n'; else if (c == 'r') c = '\r'; else if (c == 't') c = '\t';
            else if (c == 'u') {
                unsigned v = 0; int ok = 1;
                for (int i = 0; i < 4; ++i) { char h = p[i]; if (!h) return -1; v <<= 4; if (h >= '0' && h <= '9') v |= (unsigned)(h - '0'); else if (h >= 'a' && h <= 'f') v |= (unsigned)(h - 'a' + 10); else if (h >= 'A' && h <= 'F') v |= (unsigned)(h - 'A' + 10); else ok = 0; }
                if (!ok) return -1; p += 4; c = v < 128 ? (char)v : '?';
            } else if (c != '"' && c != '\\' && c != '/') return -1;
            if (n + 1 >= cap) return -1; out[n++] = c;
        } else { if (n + 1 >= cap) return -1; out[n++] = *p++; }
    }
    if (*p != '"') return -1; out[n] = 0; return 0;
}

static int extract_int(const char *s, const char *key, int *value) {
    char pat[64]; snprintf(pat, sizeof pat, "\"%s\":", key); const char *p = strstr(s, pat); if (!p) return -1; p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    if (!(*p == '-' || (*p >= '0' && *p <= '9'))) return -1;
    char *end = NULL; long v = strtol(p, &end, 10); if (end == p) return -1; *value = (int)v; return 0;
}

static int extract_u64(const char *raw, const char *key, unsigned long long *value) {
    char pat[64]; snprintf(pat, sizeof pat, "\"%s\":", key); const char *p = strstr(raw, pat); if (!p) return -1; p += strlen(pat);
    while (*p == ' ' || *p == '\t') p++;
    if (!(*p >= '0' && *p <= '9')) return -1;
    char *end = NULL; unsigned long long v = _strtoui64(p, &end, 10); if (end == p) return -1; *value = v; return 0;
}

static int parse_response(const char *raw, AethAiResult *r) {
    char content[8192];
    if (extract_string(raw, "content", content, sizeof content)) { seterr(r->error, sizeof r->error, "gateway response has no string message.content"); return -1; }
    if (!strstr(content, "aether.render.draw_frame")) { seterr(r->error, sizeof r->error, "tool-call envelope has wrong tool name"); return -1; }
    if (extract_string(content, "shading", r->shading, sizeof r->shading)) { seterr(r->error, sizeof r->error, "tool-call envelope lacks shading"); return -1; }
    if (extract_string(content, "tool", r->tool, sizeof r->tool)) { seterr(r->error, sizeof r->error, "tool-call envelope lacks tool"); return -1; }
    if (extract_int(content, "vertex_count", &r->vertex_count) || extract_int(content, "triangle_count", &r->triangle_count) ||
        extract_int(content, "light_count", &r->light_count) || extract_int(content, "gamma_mode", &r->gamma_mode) || extract_int(content, "cull_mode", &r->cull_mode)) {
        seterr(r->error, sizeof r->error, "tool-call numeric fields missing or malformed"); return -1;
    }
    (void)extract_u64(raw, "prompt_tokens", &r->prompt_tokens);
    (void)extract_u64(raw, "completion_tokens", &r->completion_tokens);
    (void)extract_u64(raw, "total_tokens", &r->total_tokens);
    if (r->vertex_count != 24 || r->triangle_count != 12 || r->light_count != 3 || r->gamma_mode != 1 || r->cull_mode != 0 || strcmp(r->shading, "blinn_phong") != 0) {
        seterr(r->error, sizeof r->error, "model validation envelope disagrees with authoritative packet"); return -1;
    }
    return 0;
}

static int http_chat_once(const AethAiConfig *cfg, const char *body, DWORD body_bytes, const wchar_t *host_w, INTERNET_PORT port, const wchar_t *path_w, const wchar_t *headers, char **response, int *status) {
    HINTERNET session = WinHttpOpen(L"AETHER-Native-C11/3.0", WINHTTP_ACCESS_TYPE_NO_PROXY, WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!session) return -1;
    WinHttpSetTimeouts(session, 8000, 8000, cfg->timeout_ms, cfg->timeout_ms);
    HINTERNET conn = WinHttpConnect(session, host_w, port, 0);
    if (!conn) { WinHttpCloseHandle(session); return -1; }
    HINTERNET req = WinHttpOpenRequest(conn, L"POST", path_w, NULL, WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, WINHTTP_FLAG_SECURE);
    if (!req) { WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; }
    DWORD hlen = (DWORD)-1L;
    BOOL ok = WinHttpSendRequest(req, headers, hlen, (LPVOID)body, body_bytes, body_bytes, 0);
    if (!ok || !WinHttpReceiveResponse(req, NULL)) { WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; }
    DWORD code = 0, sz = sizeof code;
    WinHttpQueryHeaders(req, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER, WINHTTP_HEADER_NAME_BY_INDEX, &code, &sz, WINHTTP_NO_HEADER_INDEX);
    *status = (int)code;
    size_t cap = 16384, used = 0; char *buf = (char*)malloc(cap);
    if (!buf) { WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; }
    for (;;) {
        DWORD avail = 0;
        if (!WinHttpQueryDataAvailable(req, &avail)) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; }
        if (avail == 0) break;
        if (used + avail + 1 > cap) { while (used + avail + 1 > cap) cap *= 2; char *nb = (char*)realloc(buf, cap); if (!nb) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; } buf = nb; }
        DWORD got = 0;
        if (!WinHttpReadData(req, buf + used, avail, &got) || got == 0) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); return -1; }
        used += got;
    }
    buf[used] = 0; *response = buf;
    WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session);
    return 0;
}

static int do_request(const AethAiConfig *cfg, const char *body, DWORD body_bytes, AethAiResult *r) {
    wchar_t url_w[300], host_w[200], path_w[220], headers[1400];
    if (utf8_to_wide(cfg->base_url, url_w, 300) < 0) { seterr(r->error, sizeof r->error, "cannot convert base URL"); return -1; }
    URL_COMPONENTS uc; memset(&uc, 0, sizeof uc); uc.dwStructSize = sizeof uc;
    uc.lpszHostName = host_w; uc.dwHostNameLength = 200; uc.lpszUrlPath = path_w; uc.dwUrlPathLength = 220;
    if (!WinHttpCrackUrl(url_w, 0, 0, &uc) || (uc.nScheme != INTERNET_SCHEME_HTTPS && uc.nScheme != INTERNET_SCHEME_HTTP)) { seterr(r->error, sizeof r->error, "base URL must be http(s)"); return -1; }
    host_w[uc.dwHostNameLength] = 0;
    path_w[uc.dwUrlPathLength] = 0;
    URL_COMPONENTS pc; memset(&pc, 0, sizeof pc); pc.dwStructSize = sizeof pc; pc.lpszHostName = L""; pc.dwHostNameLength = 0; pc.lpszUrlPath = path_w; pc.dwUrlPathLength = 220;
    /* Append /chat/completions. */
    size_t plen = wcslen(path_w); if (plen + 20 >= 220) { seterr(r->error, sizeof r->error, "base URL path too long"); return -1; }
    if (plen && path_w[plen - 1] == L'/') path_w[plen - 1] = 0;
    wcscat(path_w, L"/chat/completions");
    wchar_t key_w[AETH_KEY_MAX]; if (utf8_to_wide(cfg->api_key, key_w, AETH_KEY_MAX) < 0) { seterr(r->error, sizeof r->error, "API key conversion failed"); return -1; }
    _snwprintf_s(headers, 1400, _TRUNCATE, L"Content-Type: application/json\r\nAuthorization: Bearer %ls\r\nAccept: application/json\r\n", key_w);
    SecureZeroMemory(key_w, sizeof key_w);
    /* WinHttpOpenRequest with WINHTTP_FLAG_SECURE is required for HTTPS; choose per scheme. */
    HINTERNET session = WinHttpOpen(L"AETHER-Native-C11/3.0", WINHTTP_ACCESS_TYPE_NO_PROXY, WINHTTP_NO_PROXY_NAME, WINHTTP_NO_PROXY_BYPASS, 0);
    if (!session) { seterr(r->error, sizeof r->error, "WinHttpOpen failed"); return -1; }
    WinHttpSetTimeouts(session, 8000, 8000, cfg->timeout_ms, cfg->timeout_ms);
    HINTERNET conn = WinHttpConnect(session, host_w, uc.nPort, 0);
    if (!conn) { WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "WinHttpConnect failed"); return -1; }
    HINTERNET req = WinHttpOpenRequest(conn, L"POST", path_w, NULL, WINHTTP_NO_REFERER, WINHTTP_DEFAULT_ACCEPT_TYPES, uc.nScheme == INTERNET_SCHEME_HTTPS ? WINHTTP_FLAG_SECURE : 0);
    if (!req) { WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "WinHttpOpenRequest failed"); return -1; }
    BOOL sent = WinHttpSendRequest(req, headers, (DWORD)-1L, (LPVOID)body, body_bytes, body_bytes, 0);
    DWORD winerr = sent ? 0 : GetLastError();
    if (sent) sent = WinHttpReceiveResponse(req, NULL);
    if (!sent) winerr = GetLastError();
    DWORD code = 0, sz = sizeof code;
    if (sent) WinHttpQueryHeaders(req, WINHTTP_QUERY_STATUS_CODE | WINHTTP_QUERY_FLAG_NUMBER, WINHTTP_HEADER_NAME_BY_INDEX, &code, &sz, WINHTTP_NO_HEADER_INDEX);
    r->http_status = (int)code;
    if (!sent) {
        snprintf(r->error, sizeof r->error, "WinHTTP transport error %lu", (unsigned long)winerr);
        WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session);
        return -1;
    }
    size_t cap = 16384, used = 0; char *buf = (char*)malloc(cap);
    if (!buf) { WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "out of memory for response"); return -1; }
    for (;;) {
        DWORD avail = 0;
        if (!WinHttpQueryDataAvailable(req, &avail) || (avail && (used + avail + 1 > cap))) {
            if (avail) { while (used + avail + 1 > cap) cap *= 2; char *nb = (char*)realloc(buf, cap); if (!nb) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "response too large"); return -1; } buf = nb; }
            else { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "WinHttpQueryDataAvailable failed"); return -1; }
        }
        if (avail == 0) break; /* re-query for next chunk if previous was resized */
        if (used + avail + 1 > cap) { while (used + avail + 1 > cap) cap *= 2; char *nb = (char*)realloc(buf, cap); if (!nb) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "response too large"); return -1; } buf = nb; }
        DWORD got = 0;
        if (!WinHttpReadData(req, buf + used, avail, &got) || got == 0) { free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session); seterr(r->error, sizeof r->error, "WinHttpReadData failed"); return -1; }
        used += got;
    }
    buf[used] = 0;
    if (code != 200 && code != 201) {
        snprintf(r->error, sizeof r->error, "gateway HTTP status %lu: %.128s", (unsigned long)code, buf);
        free(buf); WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session);
        return -1;
    }
    int rc = parse_response(buf, r); free(buf);
    WinHttpCloseHandle(req); WinHttpCloseHandle(conn); WinHttpCloseHandle(session);
    return rc;
}

typedef struct {
    const AethAiConfig *cfg;
    const char *body; DWORD body_bytes;
    int requests; AethAiResult *results;
    LONG next_index, active, max_active;
    LARGE_INTEGER freq, start, end;
} BatchCtx;

static DWORD WINAPI batch_worker(LPVOID arg) {
    BatchCtx *ctx = (BatchCtx*)arg;
    for (;;) {
        LONG index = InterlockedIncrement(&ctx->next_index) - 1;
        if (index >= ctx->requests) break;
        AethAiResult *r = &ctx->results[index]; r->index = (int)index;
        LONG active = InterlockedIncrement(&ctx->active);
        for (;;) { LONG old = ctx->max_active; if (active <= old || InterlockedCompareExchange(&ctx->max_active, active, old) == old) break; }
        LARGE_INTEGER t0, t1; QueryPerformanceCounter(&t0);
        int attempts = 0; BOOL ok = FALSE;
        for (int a = 0; a <= ctx->cfg->max_retries; ++a) {
            attempts++; r->error[0] = 0; r->http_status = 0; r->tool[0] = 0; r->shading[0] = 0;
            if (do_request(ctx->cfg, ctx->body, ctx->body_bytes, r) == 0) { ok = TRUE; break; }
            if (r->http_status == 400 || r->http_status == 401 || r->http_status == 403) break;
            Sleep((DWORD)(450u * (DWORD)(a + 1)));
        }
        QueryPerformanceCounter(&t1); r->latency_ms = 1000.0 * (double)(t1.QuadPart - t0.QuadPart) / (double)ctx->freq.QuadPart;
        r->ok = ok ? 1 : 0; r->attempts = attempts;
        InterlockedDecrement(&ctx->active);
    }
    return 0;
}

int aeth_ai_run_batch(const AethAiConfig *cfg, int requests, AethAiResult *results, AethAiStats *stats) {
    memset(stats, 0, sizeof *stats);
    if (requests <= 0 || requests > 1000) return -1;
    int conc = cfg->concurrency; if (conc < 1) conc = 1; if (conc > 100) conc = 100; if (conc > requests) conc = requests;
    char *body = NULL; DWORD body_bytes = 0;
    if (build_chat_body(cfg, &body, &body_bytes)) return -1;
    BatchCtx ctx; memset(&ctx, 0, sizeof ctx);
    ctx.cfg = cfg; ctx.body = body; ctx.body_bytes = body_bytes; ctx.requests = requests; ctx.results = results;
    QueryPerformanceFrequency(&ctx.freq); QueryPerformanceCounter(&ctx.start);
    HANDLE threads[100];
    for (int i = 0; i < conc; ++i) threads[i] = CreateThread(NULL, 0, batch_worker, &ctx, 0, NULL);
    /* Join any created threads; if creation failed above, still let launched ones finish. */
    for (int i = 0; i < conc; ++i) if (threads[i]) { WaitForSingleObject(threads[i], INFINITE); CloseHandle(threads[i]); }
    long long sum_p = 0, sum_c = 0, sum_t = 0, attempts = 0;
    for (int i = 0; i < requests; ++i) {
        if (results[i].ok) { stats->succeeded++; sum_p += (long long)results[i].prompt_tokens; sum_c += (long long)results[i].completion_tokens; sum_t += (long long)results[i].total_tokens; }
        else stats->failed++;
        attempts += results[i].attempts;
    }
    QueryPerformanceCounter(&ctx.end);
    stats->requested = requests; stats->concurrency = conc; stats->completed = requests;
    stats->total_attempts = (int)attempts; stats->max_active = (int)ctx.max_active;
    stats->prompt_tokens = (unsigned long long)sum_p; stats->completion_tokens = (unsigned long long)sum_c; stats->total_tokens = (unsigned long long)sum_t;
    stats->elapsed_ms = 1000.0 * (double)(ctx.end.QuadPart - ctx.start.QuadPart) / (double)ctx.freq.QuadPart;
    free(body);
    return 0;
}
