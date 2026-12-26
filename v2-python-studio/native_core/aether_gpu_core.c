/*
 * AETHER native deterministic GPU kernel (v2.0).
 * Build with MSVC: cl /std:c11 /O2 /LD ... aether_gpu_core.c ... /link gdi32.lib user32.lib
 * No third-party libraries. Only C11 runtime and Win32 GDI/user32 are used here.
 */
#define WIN32_LEAN_AND_MEAN
#define _CRT_SECURE_NO_WARNINGS
#define AETHER_CORE_BUILD 1
#include <windows.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#include <float.h>

#ifdef _MSC_VER
#define AETHER_EXPORT __declspec(dllexport)
#else
#define AETHER_EXPORT
#endif

typedef struct AetherLight {
    float direction[3];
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
    int32_t width, height, vertex_count, index_count, light_count;
    int32_t cull_mode, gamma_mode, _reserved0;
    const float *positions;
    const float *normals;
    const int32_t *indices;
    const float *mvp;
    const float *model;
    const float *normal_matrix;
    const float *view_pos;
    const AetherLight *lights;
    const AetherMaterial *material;
    const float *clear_color;
    uint8_t *out_rgb;
} AetherRenderParams;

typedef struct AetherYuvParams {
    const uint8_t *y, *u, *v;
    int32_t src_width, src_height, stride_y, stride_u, stride_v;
    int32_t dst_width, dst_height, tile_x, tile_y, tile_width, tile_height;
    int32_t out_stride, matrix;
    double gamma;
    uint8_t *out_rgb;
} AetherYuvParams;

typedef struct ScreenVertex {
    double x, y, z, w;
    double world[3];
    double normal[3];
} ScreenVertex;

static double aether_clamp(double v, double lo, double hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static double aether_edge(double ax, double ay, double bx, double by, double px, double py) {
    return (px - ax) * (by - ay) - (py - ay) * (bx - ax);
}

static double aether_dot3(const double a[3], const double b[3]) {
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
}

static void aether_normalize3(double v[3]) {
    double len = sqrt(aether_dot3(v, v));
    if (len > 1e-15) {
        v[0] /= len; v[1] /= len; v[2] /= len;
    } else {
        v[0] = 0.0; v[1] = 0.0; v[2] = 1.0;
    }
}

static void aether_mat4_vec(const float *m, const double v[4], double out[4]) {
    int r, c;
    for (r = 0; r < 4; ++r) {
        double s = 0.0;
        for (c = 0; c < 4; ++c) s += (double)m[c * 4 + r] * v[c];
        out[r] = s;
    }
}

static void aether_normal_matrix_vec(const float *nm, const float *model, const double v[3], double out[3]) {
    int r, c;
    for (r = 0; r < 3; ++r) {
        double s = 0.0;
        for (c = 0; c < 3; ++c) {
            double m = nm ? (double)nm[c * 3 + r] : (double)model[c * 4 + r];
            s += m * v[c];
        }
        out[r] = s;
    }
}

static uint8_t aether_quantize(double linear, int gamma_mode) {
    double v = aether_clamp(linear, 0.0, 1.0);
    if (gamma_mode == 1) {
        if (v <= 0.0031308) v = 12.92 * v;
        else v = 1.055 * pow(v, 1.0 / 2.4) - 0.055;
    }
    v = floor(v * 255.0 + 0.5);
    if (v < 0.0) v = 0.0;
    if (v > 255.0) v = 255.0;
    return (uint8_t)v;
}

AETHER_EXPORT int __cdecl aether_core_version(void) {
    return 200;
}

AETHER_EXPORT const char *__cdecl aether_core_version_string(void) {
    return "AETHER deterministic software GPU core 2.0.0 (C11, x64)";
}

AETHER_EXPORT int __cdecl aether_render_3d(const AetherRenderParams *p) {
    ScreenVertex *sv = NULL;
    double *depth = NULL;
    int i, t;
    size_t pixels;
    if (!p || !p->positions || !p->indices || !p->mvp || !p->model || !p->material || !p->clear_color || !p->out_rgb) return -1;
    if (p->width <= 0 || p->height <= 0 || p->width > 16384 || p->height > 16384) return -2;
    if (p->vertex_count <= 0 || p->index_count <= 0 || (p->index_count % 3) != 0) return -3;
    if (p->light_count < 0 || p->light_count > 64) return -4;
    if (p->light_count > 0 && !p->lights) return -5;
    pixels = (size_t)p->width * (size_t)p->height;
    sv = (ScreenVertex *)malloc((size_t)p->vertex_count * sizeof(ScreenVertex));
    depth = (double *)malloc(pixels * sizeof(double));
    if (!sv || !depth) {
        free(sv); free(depth);
        return -10;
    }
    {
        uint8_t cr = aether_quantize((double)p->clear_color[0], p->gamma_mode);
        uint8_t cg = aether_quantize((double)p->clear_color[1], p->gamma_mode);
        uint8_t cb = aether_quantize((double)p->clear_color[2], p->gamma_mode);
        for (size_t k = 0; k < pixels; ++k) {
            p->out_rgb[k * 3 + 0] = cr;
            p->out_rgb[k * 3 + 1] = cg;
            p->out_rgb[k * 3 + 2] = cb;
            depth[k] = -DBL_MAX;
        }
    }
    for (i = 0; i < p->vertex_count; ++i) {
        double pos4[4], clip[4], world[4], normal[3];
        pos4[0] = p->positions[i * 3 + 0];
        pos4[1] = p->positions[i * 3 + 1];
        pos4[2] = p->positions[i * 3 + 2];
        pos4[3] = 1.0;
        aether_mat4_vec(p->mvp, pos4, clip);
        aether_mat4_vec(p->model, pos4, world);
        if (p->normals) {
            double n[3] = {p->normals[i * 3 + 0], p->normals[i * 3 + 1], p->normals[i * 3 + 2]};
            aether_normal_matrix_vec(p->normal_matrix, p->model, n, normal);
            aether_normalize3(normal);
        } else {
            normal[0] = 0.0; normal[1] = 0.0; normal[2] = 0.0;
        }
        sv[i].w = clip[3];
        sv[i].world[0] = world[0]; sv[i].world[1] = world[1]; sv[i].world[2] = world[2];
        sv[i].normal[0] = normal[0]; sv[i].normal[1] = normal[1]; sv[i].normal[2] = normal[2];
        if (fabs(clip[3]) > 1e-15) {
            double invw = 1.0 / clip[3];
            double ndc_x = clip[0] * invw;
            double ndc_y = clip[1] * invw;
            sv[i].x = (ndc_x * 0.5 + 0.5) * (double)p->width;
            sv[i].y = (1.0 - (ndc_y * 0.5 + 0.5)) * (double)p->height;
            sv[i].z = clip[2] * invw;
        } else {
            sv[i].x = 0.0; sv[i].y = 0.0; sv[i].z = -2.0;
        }
    }
    for (t = 0; t < p->index_count; t += 3) {
        int ia = p->indices[t], ib = p->indices[t + 1], ic = p->indices[t + 2];
        ScreenVertex v0, v1, v2;
        double area, inv_area, minx_d, maxx_d, miny_d, maxy_d;
        int minx, maxx, miny, maxy, y;
        if (ia < 0 || ib < 0 || ic < 0 || ia >= p->vertex_count || ib >= p->vertex_count || ic >= p->vertex_count) {
            free(sv); free(depth); return -6;
        }
        v0 = sv[ia]; v1 = sv[ib]; v2 = sv[ic];
        /* The prototype skips homogeneous triangles with a vertex at/behind the eye. */
        if (v0.w <= 1e-7 || v1.w <= 1e-7 || v2.w <= 1e-7) continue;
        area = aether_edge(v0.x, v0.y, v1.x, v1.y, v2.x, v2.y);
        if (fabs(area) < 1e-12) continue;
        if (p->cull_mode == 1 && area < 0.0) continue;
        if (p->cull_mode == 2 && area > 0.0) continue;
        minx_d = fmin(v0.x, fmin(v1.x, v2.x));
        maxx_d = fmax(v0.x, fmax(v1.x, v2.x));
        miny_d = fmin(v0.y, fmin(v1.y, v2.y));
        maxy_d = fmax(v0.y, fmax(v1.y, v2.y));
        minx = (int)floor(minx_d); maxx = (int)ceil(maxx_d) - 1;
        miny = (int)floor(miny_d); maxy = (int)ceil(maxy_d) - 1;
        if (minx < 0) minx = 0;
        if (miny < 0) miny = 0;
        if (maxx >= p->width) maxx = p->width - 1;
        if (maxy >= p->height) maxy = p->height - 1;
        if (minx > maxx || miny > maxy) continue;
        inv_area = 1.0 / area;
        {
            double face_n[3] = {0.0, 0.0, 0.0};
            if (!p->normals) {
                double e1[3], e2[3];
                int k;
                for (k = 0; k < 3; ++k) {
                    e1[k] = v1.world[k] - v0.world[k];
                    e2[k] = v2.world[k] - v0.world[k];
                }
                face_n[0] = e1[1] * e2[2] - e1[2] * e2[1];
                face_n[1] = e1[2] * e2[0] - e1[0] * e2[2];
                face_n[2] = e1[0] * e2[1] - e1[1] * e2[0];
                aether_normalize3(face_n);
            }
            for (y = miny; y <= maxy; ++y) {
                int x;
                for (x = minx; x <= maxx; ++x) {
                    double px = (double)x + 0.5, py = (double)y + 0.5;
                    double w0 = aether_edge(v1.x, v1.y, v2.x, v2.y, px, py) * inv_area;
                    double w1 = aether_edge(v2.x, v2.y, v0.x, v0.y, px, py) * inv_area;
                    double w2 = aether_edge(v0.x, v0.y, v1.x, v1.y, px, py) * inv_area;
                    double z, world[3], normal[3], view[3], col[3];
                    size_t idx = (size_t)y * (size_t)p->width + (size_t)x;
                    int k, li;
                    if (w0 < -1e-12 || w1 < -1e-12 || w2 < -1e-12) continue;
                    z = w0 * v0.z + w1 * v1.z + w2 * v2.z;
                    if (!(z > depth[idx])) continue;
                    depth[idx] = z;
                    for (k = 0; k < 3; ++k) {
                        world[k] = w0 * v0.world[k] + w1 * v1.world[k] + w2 * v2.world[k];
                        if (p->normals) normal[k] = w0 * v0.normal[k] + w1 * v1.normal[k] + w2 * v2.normal[k];
                        else normal[k] = face_n[k];
                    }
                    aether_normalize3(normal);
                    for (k = 0; k < 3; ++k) view[k] = (double)p->view_pos[k] - world[k];
                    aether_normalize3(view);
                    if (aether_dot3(normal, view) < 0.0) {
                        normal[0] = -normal[0]; normal[1] = -normal[1]; normal[2] = -normal[2];
                    }
                    col[0] = (double)p->material->base_color[0] * p->material->ambient + (double)p->material->base_color[0] * p->material->emissive;
                    col[1] = (double)p->material->base_color[1] * p->material->ambient + (double)p->material->base_color[1] * p->material->emissive;
                    col[2] = (double)p->material->base_color[2] * p->material->ambient + (double)p->material->base_color[2] * p->material->emissive;
                    for (li = 0; li < p->light_count; ++li) {
                        const AetherLight *L = &p->lights[li];
                        double ld[3] = {-(double)L->direction[0], -(double)L->direction[1], -(double)L->direction[2]};
                        double ndotl, spec = 0.0, half[3], ndoth;
                        aether_normalize3(ld);
                        ndotl = aether_dot3(normal, ld);
                        if (ndotl <= 0.0) continue;
                        if (p->material->shininess > 0.0) {
                            half[0] = ld[0] + view[0]; half[1] = ld[1] + view[1]; half[2] = ld[2] + view[2];
                            aether_normalize3(half);
                            ndoth = aether_dot3(normal, half);
                            if (ndoth > 0.0) spec = pow(ndoth, (double)p->material->shininess);
                        }
                        for (k = 0; k < 3; ++k) {
                            double li_c = (double)L->color[k] * (double)L->intensity;
                            col[k] += (double)p->material->base_color[k] * (double)p->material->diffuse * ndotl * li_c;
                            col[k] += (double)p->material->specular * spec * li_c;
                        }
                    }
                    p->out_rgb[idx * 3 + 0] = aether_quantize(col[0], p->gamma_mode);
                    p->out_rgb[idx * 3 + 1] = aether_quantize(col[1], p->gamma_mode);
                    p->out_rgb[idx * 3 + 2] = aether_quantize(col[2], p->gamma_mode);
                }
            }
        }
    }
    free(sv);
    free(depth);
    return 0;
}

static double aether_sample_bilinear(const uint8_t *plane, int stride, int sw, int sh, double sx, double sy) {
    int x0, y0, x1, y1;
    double fx, fy, a, b, c, d;
    if (sx < 0.0) sx = 0.0;
    if (sy < 0.0) sy = 0.0;
    if (sx > (double)(sw - 1)) sx = (double)(sw - 1);
    if (sy > (double)(sh - 1)) sy = (double)(sh - 1);
    x0 = (int)floor(sx); y0 = (int)floor(sy);
    x1 = x0 + 1 < sw ? x0 + 1 : sw - 1;
    y1 = y0 + 1 < sh ? y0 + 1 : sh - 1;
    fx = sx - (double)x0; fy = sy - (double)y0;
    a = (double)plane[(size_t)y0 * (size_t)stride + (size_t)x0];
    b = (double)plane[(size_t)y0 * (size_t)stride + (size_t)x1];
    c = (double)plane[(size_t)y1 * (size_t)stride + (size_t)x0];
    d = (double)plane[(size_t)y1 * (size_t)stride + (size_t)x1];
    return (a * (1.0 - fx) + b * fx) * (1.0 - fy) + (c * (1.0 - fx) + d * fx) * fy;
}

AETHER_EXPORT int __cdecl aether_yuv444_to_rgb_tile(const AetherYuvParams *p) {
    int tw, th, tx, ty, x, y;
    if (!p || !p->y || !p->u || !p->v || !p->out_rgb) return -1;
    if (p->src_width <= 0 || p->src_height <= 0 || p->dst_width <= 0 || p->dst_height <= 0) return -2;
    if (p->stride_y < p->src_width || p->stride_u < p->src_width || p->stride_v < p->src_width) return -3;
    if (p->out_stride < p->dst_width * 3) return -4;
    tx = p->tile_x; ty = p->tile_y;
    tw = p->tile_width > 0 ? p->tile_width : p->dst_width;
    th = p->tile_height > 0 ? p->tile_height : p->dst_height;
    if (tx < 0 || ty < 0 || tw <= 0 || th <= 0 || tx + tw > p->dst_width || ty + th > p->dst_height) return -5;
    if (p->matrix != 0 && p->matrix != 1) return -6;
    if (!(p->gamma > 0.0)) return -7;
    for (y = 0; y < th; ++y) {
        double sy = ((double)(ty + y) + 0.5) * (double)p->src_height / (double)p->dst_height - 0.5;
        for (x = 0; x < tw; ++x) {
            double sx = ((double)(tx + x) + 0.5) * (double)p->src_width / (double)p->dst_width - 0.5;
            double yy = aether_sample_bilinear(p->y, p->stride_y, p->src_width, p->src_height, sx, sy);
            double uu = aether_sample_bilinear(p->u, p->stride_u, p->src_width, p->src_height, sx, sy);
            double vv = aether_sample_bilinear(p->v, p->stride_v, p->src_width, p->src_height, sx, sy);
            double yl, cb, cr, r, g, b;
            uint8_t *dst = p->out_rgb + (size_t)(ty + y) * (size_t)p->out_stride + (size_t)(tx + x) * 3;
            if (p->matrix == 0) {
                yl = (yy - 16.0) / 219.0;
                cb = (uu - 128.0) / 224.0;
                cr = (vv - 128.0) / 224.0;
            } else {
                yl = yy / 255.0;
                cb = (uu - 128.0) / 255.0;
                cr = (vv - 128.0) / 255.0;
            }
            r = yl + 1.5748 * cr;
            g = yl - 0.1873 * cb - 0.4681 * cr;
            b = yl + 1.8556 * cb;
            r = aether_clamp(r, 0.0, 1.0);
            g = aether_clamp(g, 0.0, 1.0);
            b = aether_clamp(b, 0.0, 1.0);
            if (fabs(p->gamma - 1.0) > 1e-12) {
                r = pow(r, 1.0 / p->gamma);
                g = pow(g, 1.0 / p->gamma);
                b = pow(b, 1.0 / p->gamma);
            }
            dst[0] = (uint8_t)aether_clamp(floor(r * 255.0 + 0.5), 0.0, 255.0);
            dst[1] = (uint8_t)aether_clamp(floor(g * 255.0 + 0.5), 0.0, 255.0);
            dst[2] = (uint8_t)aether_clamp(floor(b * 255.0 + 0.5), 0.0, 255.0);
        }
    }
    return 0;
}

AETHER_EXPORT int __cdecl aether_gdi_present(void *hwnd, const uint8_t *rgb, int width, int height,
                                             int dst_x, int dst_y, int dst_w, int dst_h) {
    HWND hwnd_val = (HWND)hwnd;
    HDC hdc;
    BITMAPINFO bmi;
    int result;
    if (!hwnd_val || !IsWindow(hwnd_val) || !rgb || width <= 0 || height <= 0) return 0;
    if (dst_w <= 0) dst_w = width;
    if (dst_h <= 0) dst_h = height;
    /* BI_RGB 24-bpp DIB scan lines are BGR; the public contract takes RGB24. Convert into a native-ordered DIB. */
    size_t pixel_bytes = (size_t)width * (size_t)height * 3u;
    uint8_t *bgr = (uint8_t*)malloc(pixel_bytes);
    if (!bgr) return 0;
    for (size_t i = 0; i < pixel_bytes; i += 3u) {
        bgr[i] = rgb[i + 2u]; bgr[i + 1u] = rgb[i + 1u]; bgr[i + 2u] = rgb[i];
    }
    hdc = GetDC(hwnd_val);
    if (!hdc) { free(bgr); return 0; }
    memset(&bmi, 0, sizeof(bmi));
    bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
    bmi.bmiHeader.biWidth = width;
    bmi.bmiHeader.biHeight = -height; /* top-down DIB */
    bmi.bmiHeader.biPlanes = 1;
    bmi.bmiHeader.biBitCount = 24;
    bmi.bmiHeader.biCompression = BI_RGB;
    if (dst_w == width && dst_h == height) {
        result = SetDIBitsToDevice(hdc, dst_x, dst_y, (DWORD)width, (DWORD)height, 0, 0, 0, (UINT)height,
                                   bgr, &bmi, DIB_RGB_COLORS);
    } else {
        SetStretchBltMode(hdc, COLORONCOLOR);
        result = StretchDIBits(hdc, dst_x, dst_y, dst_w, dst_h, 0, 0, width, height,
                               bgr, &bmi, DIB_RGB_COLORS, SRCCOPY);
    }
    ReleaseDC(hwnd_val, hdc);
    free(bgr);
    return result;
}
