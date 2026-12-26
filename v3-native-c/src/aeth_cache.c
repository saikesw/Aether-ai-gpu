#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include "aeth_cache.h"

#pragma pack(push, 1)
typedef struct {
    char magic[4];
    uint32_t version, header_bytes, width, height, fps_milli, frame_count;
    uint64_t index_offset, data_offset, payload_bytes;
    uint8_t reserved[12];
} AethDiskHeader;
#pragma pack(pop)

static void seterr(char *e, size_t n, const char *m) { if (e && n) { strncpy(e, m, n - 1); e[n - 1] = 0; } }

void aeth_cache_init(AethCache *c, size_t limit) { memset(c, 0, sizeof *c); c->heap_limit = limit; }

void aeth_cache_free(AethCache *c) {
    if (c->frames) for (uint32_t i = 0; i < c->frame_count; ++i) free(c->frames[i]);
    free(c->frames); free(c->reference_indices);
    uint32_t w = c->width, h = c->height, fps = c->fps_milli;
    size_t limit = c->heap_limit;
    memset(c, 0, sizeof *c);
    c->width = w; c->height = h; c->fps_milli = fps;
    c->heap_limit = limit;
}

int aeth_cache_add(AethCache *c, const uint8_t *rgb, size_t bytes, uint32_t width, uint32_t height) {
    if (!rgb || width == 0 || height == 0 || bytes != (size_t)width * height * 3u) return -1;
    if (c->frame_count && (c->width != width || c->height != height)) return -2;
    size_t frame_bytes = (size_t)width * height * 3u;
    if (c->frame_count >= 100000u) return -3;
    if (c->heap_used + frame_bytes > c->heap_limit) return -4;
    uint8_t *copy = (uint8_t*)malloc(frame_bytes);
    if (!copy) return -5;
    memcpy(copy, rgb, frame_bytes);
    uint32_t old = c->frame_count;
    uint8_t **nf = (uint8_t**)realloc(c->frames, (size_t)(old + 1u) * sizeof(uint8_t*));
    if (!nf) { free(copy); return -5; }
    c->frames = nf;
    int32_t *ni = (int32_t*)realloc(c->reference_indices, (size_t)(old + 1u) * sizeof(int32_t));
    if (!ni) { return -5; }
    c->reference_indices = ni;
    c->frames[old] = copy; c->reference_indices[old] = -1;
    c->frame_count = old + 1u; c->width = width; c->height = height; c->frame_bytes = frame_bytes;
    if (!c->fps_milli) c->fps_milli = 6000u;
    c->heap_used += frame_bytes;
    return 0;
}

int aeth_cache_add_reference(AethCache *c, int frame_index, const uint8_t *rgb, size_t bytes) {
    if (frame_index < 0 || (uint32_t)frame_index >= c->frame_count || bytes != c->frame_bytes) return -1;
    if (c->heap_used + bytes > c->heap_limit) return -4;
    uint8_t *copy = (uint8_t*)malloc(bytes);
    if (!copy) return -5;
    memcpy(copy, rgb, bytes);
    /* Replace any previous reference to keep heap accounting exact. */
    if (c->reference_indices[frame_index] >= 0) {
        int old = c->reference_indices[frame_index];
        free(c->frames[old]); c->heap_used -= c->frame_bytes;
    }
    uint32_t oldn = c->frame_count;
    uint8_t **nf = (uint8_t**)realloc(c->frames, (size_t)(oldn + 1u) * sizeof(uint8_t*));
    if (!nf) { free(copy); return -5; }
    c->frames = nf;
    int32_t *ni = (int32_t*)realloc(c->reference_indices, (size_t)(oldn + 1u) * sizeof(int32_t));
    if (!ni) { free(copy); return -5; }
    c->reference_indices = ni;
    c->frames[oldn] = copy; c->reference_indices[oldn] = -1;
    c->reference_indices[frame_index] = (int32_t)oldn;
    c->frame_count = oldn + 1u; c->heap_used += bytes;
    return 0;
}

int aeth_cache_validate(AethCache *c, char *error, size_t error_bytes) {
    if (c->frame_count == 0 || c->width == 0 || c->height == 0) { seterr(error, error_bytes, "cache is empty or dimensions invalid"); return -1; }
    size_t expect = (size_t)c->width * c->height * 3u;
    if (c->heap_used > c->heap_limit) { seterr(error, error_bytes, "cache exceeds heap quota"); return -1; }
    for (uint32_t i = 0; i < c->frame_count; ++i) {
        if (!c->frames[i]) { seterr(error, error_bytes, "cache frame pointer is null"); return -1; }
        size_t counted = 0;
        for (uint32_t j = 0; j < c->frame_count; ++j) if (c->frames[j] == c->frames[i]) counted++;
        if (counted != 1) { seterr(error, error_bytes, "cache contains aliased or duplicate frame allocations"); return -1; }
        if (c->reference_indices[i] >= (int32_t)c->frame_count) { seterr(error, error_bytes, "reference index out of bounds"); return -1; }
    }
    if (c->heap_used < expect * c->frame_count) { seterr(error, error_bytes, "heap accounting is smaller than stored frames"); return -1; }
    return 0;
}

int aeth_cache_save(AethCache *c, const wchar_t *path, char *error, size_t error_bytes) {
    if (aeth_cache_validate(c, error, error_bytes)) return -1;
    AethDiskHeader h; memset(&h, 0, sizeof h);
    memcpy(h.magic, AETH_CACHE_MAGIC, 4);
    h.version = AETH_CACHE_VERSION; h.header_bytes = sizeof h;
    h.width = c->width; h.height = c->height; h.fps_milli = c->fps_milli; h.frame_count = c->frame_count;
    h.index_offset = sizeof h;
    h.data_offset = sizeof h + ((uint64_t)c->frame_count + 1u) * sizeof(uint64_t);
    h.payload_bytes = (uint64_t)c->frame_bytes * c->frame_count;
    uint64_t *offsets = (uint64_t*)malloc(((size_t)c->frame_count + 1u) * sizeof(uint64_t));
    if (!offsets) { seterr(error, error_bytes, "out of memory for offsets"); return -1; }
    uint64_t off = 0;
    for (uint32_t i = 0; i <= c->frame_count; ++i) { offsets[i] = off; if (i < c->frame_count) off += c->frame_bytes; }
    HANDLE f = CreateFileW(path, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) { free(offsets); seterr(error, error_bytes, "cannot create .aeth file"); return -1; }
    DWORD written = 0; int ok = 1;
    ok &= WriteFile(f, &h, sizeof h, &written, NULL) && written == sizeof h;
    DWORD index_bytes = (DWORD)(((size_t)c->frame_count + 1u) * sizeof(uint64_t));
    ok &= WriteFile(f, offsets, index_bytes, &written, NULL) && written == index_bytes;
    for (uint32_t i = 0; ok && i < c->frame_count; ++i) ok &= WriteFile(f, c->frames[i], (DWORD)c->frame_bytes, &written, NULL) && written == c->frame_bytes;
    if (ok) { FlushFileBuffers(f); }
    CloseHandle(f); free(offsets);
    if (!ok) { seterr(error, error_bytes, "failed while writing .aeth payload/index"); return -1; }
    return 0;
}

int aeth_cache_load(AethCache *c, const wchar_t *path, char *error, size_t error_bytes) {
    HANDLE f = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
    if (f == INVALID_HANDLE_VALUE) { seterr(error, error_bytes, "cannot open .aeth file"); return -1; }
    LARGE_INTEGER size; if (!GetFileSizeEx(f, &size) || size.QuadPart < (LONGLONG)AETH_CACHE_HEADER_BYTES) { CloseHandle(f); seterr(error, error_bytes, "file is too small"); return -1; }
    AethDiskHeader h; DWORD got = 0;
    if (!ReadFile(f, &h, sizeof h, &got, NULL) || got != sizeof h || memcmp(h.magic, AETH_CACHE_MAGIC, 4) || h.version != AETH_CACHE_VERSION || h.header_bytes != sizeof h) { CloseHandle(f); seterr(error, error_bytes, "bad .aeth header/version"); return -1; }
    if (h.width == 0 || h.height == 0 || h.width > 4096 || h.height > 4096 || h.frame_count == 0 || h.frame_count > 100000u) { CloseHandle(f); seterr(error, error_bytes, "invalid .aeth dimensions/count"); return -1; }
    uint64_t frame_bytes = (uint64_t)h.width * h.height * 3u;
    uint64_t index_bytes = ((uint64_t)h.frame_count + 1u) * sizeof(uint64_t);
    if (h.index_offset < sizeof h || h.data_offset != h.index_offset + index_bytes || h.payload_bytes != frame_bytes * h.frame_count || (uint64_t)size.QuadPart != h.data_offset + h.payload_bytes) { CloseHandle(f); seterr(error, error_bytes, ".aeth layout/length mismatch"); return -1; }
    uint64_t w = h.width, ht = h.height, fps = h.fps_milli;
    aeth_cache_free(c);
    c->width = (uint32_t)w; c->height = (uint32_t)ht; c->fps_milli = (uint32_t)fps;
    if (c->heap_limit == 0) c->heap_limit = (size_t)h.payload_bytes + 32u * 1024u * 1024u;
    if (frame_bytes > SIZE_MAX / h.frame_count || h.payload_bytes > c->heap_limit) { CloseHandle(f); seterr(error, error_bytes, ".aeth payload exceeds heap quota for this load"); return -1; }
    LARGE_INTEGER pos; pos.QuadPart = (LONGLONG)h.index_offset;
    if (!SetFilePointerEx(f, pos, NULL, FILE_BEGIN)) { CloseHandle(f); seterr(error, error_bytes, "cannot seek .aeth index"); return -1; }
    uint64_t *offsets = (uint64_t*)malloc((size_t)index_bytes);
    if (!offsets) { CloseHandle(f); seterr(error, error_bytes, "out of memory for index"); return -1; }
    if (!ReadFile(f, offsets, (DWORD)index_bytes, &got, NULL) || got != index_bytes) { free(offsets); CloseHandle(f); seterr(error, error_bytes, "cannot read .aeth offsets"); return -1; }
    for (uint32_t i = 0; i <= h.frame_count; ++i) {
        uint64_t want = (uint64_t)i * frame_bytes;
        if (offsets[i] != want) { free(offsets); CloseHandle(f); seterr(error, error_bytes, ".aeth offset table is corrupt"); return -1; }
    }
    free(offsets);
    c->fps_milli = h.fps_milli; c->frame_bytes = (size_t)frame_bytes; c->frame_count = 0; c->heap_used = 0;
    c->frames = (uint8_t**)calloc(h.frame_count, sizeof(uint8_t*));
    c->reference_indices = (int32_t*)malloc(h.frame_count * sizeof(int32_t));
    if (!c->frames || !c->reference_indices) { CloseHandle(f); seterr(error, error_bytes, "out of memory for .aeth frame pointers"); return -1; }
    for (uint32_t i = 0; i < h.frame_count; ++i) c->reference_indices[i] = -1;
    pos.QuadPart = (LONGLONG)h.data_offset; SetFilePointerEx(f, pos, NULL, FILE_BEGIN);
    for (uint32_t i = 0; i < h.frame_count; ++i) {
        uint8_t *buf = (uint8_t*)malloc((size_t)frame_bytes);
        if (!buf || !ReadFile(f, buf, (DWORD)frame_bytes, &got, NULL) || got != frame_bytes) { free(buf); CloseHandle(f); seterr(error, error_bytes, "cannot read .aeth RGB payload"); return -1; }
        c->frames[i] = buf; c->frame_count = i + 1u; c->heap_used += (size_t)frame_bytes;
    }
    CloseHandle(f);
    return aeth_cache_validate(c, error, error_bytes);
}

double aeth_metric_psnr(const uint8_t *a, const uint8_t *b, size_t bytes, double *mae, double *match_percent) {
    double sum_abs = 0.0, sum_sq = 0.0; size_t exact = 0;
    for (size_t i = 0; i < bytes; ++i) {
        int d = (int)a[i] - (int)b[i];
        int ad = d < 0 ? -d : d;
        sum_abs += ad; sum_sq += (double)d * (double)d;
        if (ad == 0) exact++;
    }
    if (mae) *mae = bytes ? sum_abs / (double)bytes : 0.0;
    if (match_percent) *match_percent = bytes ? 100.0 * (double)exact / (double)bytes : 100.0;
    if (!bytes || sum_sq == 0.0) return INFINITY;
    return 10.0 * log10((255.0 * 255.0) / (sum_sq / (double)bytes));
}

double aeth_metric_pixel_match(const uint8_t *a, const uint8_t *b, size_t pixels) {
    size_t exact = 0;
    for (size_t i = 0; i < pixels; ++i) {
        if (a[i * 3] == b[i * 3] && a[i * 3 + 1] == b[i * 3 + 1] && a[i * 3 + 2] == b[i * 3 + 2]) exact++;
    }
    return pixels ? 100.0 * (double)exact / (double)pixels : 100.0;
}

void aeth_cache_print_metrics(const AethCache *c) {
    printf("cache frames=%u width=%u height=%u heap_used=%llu heap_limit=%llu\n", c->frame_count, c->width, c->height,
           (unsigned long long)c->heap_used, (unsigned long long)c->heap_limit);
}
