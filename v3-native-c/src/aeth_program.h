#pragma once
#include "aether_protocol.h"

int aeth_program_build_cube(AethBytes *out, int width, int height, int frames);
int aeth_program_build_yuv_probe(AethBytes *out, int width, int height);
int aeth_write_ppm(const wchar_t *path, const uint8_t *rgb, int width, int height);
int aeth_read_ppm(const wchar_t *path, uint8_t **rgb, int *width, int *height);
