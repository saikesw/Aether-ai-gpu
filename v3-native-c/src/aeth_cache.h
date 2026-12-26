#pragma once
#include <stdint.h>
#include <stddef.h>

#define AETH_CACHE_MAGIC "AETH"
#define AETH_CACHE_VERSION 1u
#define AETH_CACHE_HEADER_BYTES 64u

typedef struct {
    uint32_t width, height, fps_milli, frame_count;
    size_t frame_bytes;
    uint8_t **frames;
    int32_t *reference_indices; /* optional pairing index into same frame array; -1 if none */
    size_t heap_limit, heap_used;
} AethCache;

void aeth_cache_init(AethCache *c, size_t heap_limit_bytes);
void aeth_cache_free(AethCache *c);
int aeth_cache_add(AethCache *c, const uint8_t *rgb, size_t bytes, uint32_t width, uint32_t height);
int aeth_cache_add_reference(AethCache *c, int frame_index, const uint8_t *rgb, size_t bytes);
int aeth_cache_validate(AethCache *c, char *error, size_t error_bytes);
int aeth_cache_save(AethCache *c, const wchar_t *path, char *error, size_t error_bytes);
int aeth_cache_load(AethCache *c, const wchar_t *path, char *error, size_t error_bytes);
void aeth_cache_print_metrics(const AethCache *c);
double aeth_metric_psnr(const uint8_t *a, const uint8_t *b, size_t bytes, double *mae, double *match_percent);
double aeth_metric_pixel_match(const uint8_t *a, const uint8_t *b, size_t pixels);
