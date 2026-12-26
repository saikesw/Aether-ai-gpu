#ifndef AETHER_GPU_CORE_H
#define AETHER_GPU_CORE_H

/*
 * AETHER deterministic software GPU core, v2.0.
 * C11 + Windows system libraries only. All matrices are column-major
 * (OpenGL convention): element(row, col) = m[col * 4 + row].
 */

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

#if defined(_WIN32)
#define AETHER_API __declspec(dllexport)
#else
#define AETHER_API
#endif

typedef struct AetherLight {
    float direction[3]; /* unit vector pointing FROM the light INTO the scene */
    float color[3];
    float intensity;
    float _pad;
} AetherLight;

typedef struct AetherMaterial {
    float base_color[3];
    float ambient;
    float diffuse;
    float specular;
    float shininess;
    float emissive;
} AetherMaterial;

typedef struct AetherRenderParams {
    int32_t width;
    int32_t height;
    int32_t vertex_count;
    int32_t index_count;
    int32_t light_count;
    int32_t cull_mode;      /* 0 = off, 1 = cull negative screen area, 2 = cull positive */
    int32_t gamma_mode;     /* 0 = clamp linear, 1 = sRGB OETF */
    int32_t _reserved0;
    const float *positions;       /* vertex_count * 3, object space */
    const float *normals;         /* vertex_count * 3 or NULL for flat geometric normals */
    const int32_t *indices;       /* index_count = triangle count * 3 */
    const float *mvp;             /* 16 floats, column-major */
    const float *model;           /* 16 floats, column-major */
    const float *normal_matrix;   /* 9 floats, column-major 3x3, or NULL -> model upper-left */
    const float *view_pos;        /* 3 floats, camera position in world space */
    const AetherLight *lights;    /* directional lights */
    const AetherMaterial *material;
    const float *clear_color;     /* 3 floats RGB 0..1 */
    uint8_t *out_rgb;             /* width * height * 3, tightly packed, top-down */
} AetherRenderParams;

typedef struct AetherYuvParams {
    const uint8_t *y;             /* full-resolution Y plane (YUV444p) */
    const uint8_t *u;
    const uint8_t *v;
    int32_t src_width;
    int32_t src_height;
    int32_t stride_y;
    int32_t stride_u;
    int32_t stride_v;
    int32_t dst_width;
    int32_t dst_height;
    int32_t tile_x;
    int32_t tile_y;
    int32_t tile_width;           /* 0 -> whole dst_width */
    int32_t tile_height;          /* 0 -> whole dst_height */
    int32_t out_stride;           /* bytes between output rows (>= dst_width * 3) */
    int32_t matrix;               /* 0 = BT.709 limited, 1 = BT.709 full */
    double gamma;                 /* 1.0 = identity; otherwise output gamma = 1/gamma */
    uint8_t *out_rgb;             /* points at destination pixel (0,0) of full dest image */
} AetherYuvParams;

/* Return codes: 0 success, negative error. */
AETHER_API int __cdecl aether_core_version(void);
AETHER_API const char *__cdecl aether_core_version_string(void);
AETHER_API int __cdecl aether_render_3d(const AetherRenderParams *params);
AETHER_API int __cdecl aether_yuv444_to_rgb_tile(const AetherYuvParams *params);
AETHER_API int __cdecl aether_gdi_present(void *hwnd, const uint8_t *rgb, int width, int height,
                                          int dst_x, int dst_y, int dst_w, int dst_h);

#ifdef __cplusplus
}
#endif
#endif
