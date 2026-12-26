#pragma once
#include <windows.h>

#define AETH_KEY_MAX 1024

typedef struct {
    char base_url[256];
    char model[160];
    char api_key[AETH_KEY_MAX];
    int concurrency;
    int max_retries;
    unsigned timeout_ms;
} AethAiConfig;

typedef struct {
    int index;
    int ok;
    int http_status;
    int attempts;
    char error[160];
    unsigned long long prompt_tokens, completion_tokens, total_tokens;
    double latency_ms;
    int vertex_count, triangle_count, light_count, gamma_mode, cull_mode;
    char shading[32];
    char tool[64];
} AethAiResult;

typedef struct {
    int requested;
    int concurrency;
    int completed;
    int succeeded;
    int failed;
    int total_attempts;
    int max_active;
    unsigned long long prompt_tokens, completion_tokens, total_tokens;
    double elapsed_ms;
} AethAiStats;

int aeth_default_key_path(wchar_t *out, int cap);
int aeth_secret_save(const wchar_t *path, const char *utf8_key, char *err, int errcap);
int aeth_secret_load(const wchar_t *path, char *utf8_key, int cap, char *err, int errcap);
int aeth_ai_load_config(AethAiConfig *cfg, char *err, int errcap);
int aeth_ai_run_batch(const AethAiConfig *cfg, int requests, AethAiResult *results, AethAiStats *stats);
