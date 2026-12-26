#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>
#include "aether_pipeline.h"
#include "aether_gpu_core.h"

static int fail(AethPipeline *p, const char *message) {
    strncpy(p->error, message, sizeof(p->error) - 1);
    p->error[sizeof(p->error) - 1] = 0;
    return -1;
}

void aeth_pipeline_init(AethPipeline *p) {
    memset(p, 0, sizeof *p);
    p->gamma_mode = 1; p->cull_mode = 0;
    p->material.base_color[0] = 0.8f; p->material.base_color[1] = 0.8f; p->material.base_color[2] = 0.8f;
    p->material.ambient = 0.15f; p->material.diffuse = 0.8f; p->material.shininess = 1.0f;
    p->mvp[0] = p->mvp[5] = p->mvp[10] = p->mvp[15] = 1.0f;
    p->model[0] = p->model[5] = p->model[10] = p->model[15] = 1.0f;
    p->view_pos[2] = 5.0f;
    p->last_draw_status = -100;
}

void aeth_pipeline_reset(AethPipeline *p) {
    free(p->positions); free(p->normals); free(p->indices); free(p->rgb);
    aeth_pipeline_init(p);
}

static int ensure_rgb(AethPipeline *p, int width, int height) {
    if (width <= 0 || height <= 0 || width > 4096 || height > 4096) return fail(p, "invalid output dimensions");
    size_t bytes = (size_t)width * (size_t)height * 3u;
    if (bytes != p->rgb_bytes) {
        uint8_t *mem = (uint8_t*)realloc(p->rgb, bytes);
        if (!mem) return fail(p, "out of memory for RGB frame");
        p->rgb = mem; p->rgb_bytes = bytes;
    }
    p->width = width; p->height = height; p->ready = 1;
    return 0;
}

int aeth_pipeline_apply(AethPipeline *p, const uint8_t *packet, size_t packet_bytes) {
    if (packet_bytes < sizeof(AethPacketHeader)) return fail(p, "truncated packet header");
    AethPacketHeader h;
    memcpy(&h, packet, sizeof h);
    if (h.bytes != packet_bytes - sizeof h) return fail(p, "payload length mismatch");
    const uint8_t *d = packet + sizeof h;
    p->error[0] = 0;
    switch (h.type) {
    case CMD_CLEAR: {
        if (h.bytes != sizeof(AethCmdClear)) return fail(p, "CMD_CLEAR payload size invalid");
        AethCmdClear c; memcpy(&c, d, sizeof c);
        if (ensure_rgb(p, c.width, c.height)) return -1;
        if (c.gamma_mode < 0 || c.gamma_mode > 1 || c.cull_mode < 0 || c.cull_mode > 2) return fail(p, "invalid gamma/cull mode");
        p->gamma_mode = c.gamma_mode; p->cull_mode = c.cull_mode;
        memcpy(p->clear_color, c.clear_color, sizeof p->clear_color);
        return 0;
    }
    case CMD_SET_MVP: {
        if (h.bytes != sizeof(AethCmdTransform)) return fail(p, "CMD_SET_MVP payload size invalid");
        AethCmdTransform t; memcpy(&t, d, sizeof t);
        for (int i = 0; i < 16; ++i) {
            if (!isfinite(t.mvp[i]) || !isfinite(t.model[i])) return fail(p, "non-finite matrix");
            p->mvp[i] = t.mvp[i]; p->model[i] = t.model[i];
        }
        for (int i = 0; i < 3; ++i) p->view_pos[i] = t.view_pos[i];
        return 0;
    }
    case CMD_UPLOAD_VERTICES: {
        if (h.bytes < sizeof(AethCmdMesh)) return fail(p, "CMD_UPLOAD_VERTICES truncated header");
        AethCmdMesh m; memcpy(&m, d, sizeof m);
        if (m.vertex_count == 0 || m.vertex_count > AETH_MAX_VERTICES || m.triangle_count == 0 || m.triangle_count > AETH_MAX_TRIANGLES)
            return fail(p, "vertex/triangle count exceeds native guardrail");
        size_t expected = sizeof m + (size_t)m.vertex_count * 12u + (size_t)m.vertex_count * 12u + (size_t)m.triangle_count * 12u;
        if (h.bytes != expected) return fail(p, "CMD_UPLOAD_VERTICES payload size invalid");
        float *pos = (float*)malloc((size_t)m.vertex_count * 12u);
        float *norm = (float*)malloc((size_t)m.vertex_count * 12u);
        uint32_t *idx = (uint32_t*)malloc((size_t)m.triangle_count * 12u);
        if (!pos || !norm || !idx) { free(pos); free(norm); free(idx); return fail(p, "mesh allocation failed"); }
        const uint8_t *q = d + sizeof m;
        memcpy(pos, q, (size_t)m.vertex_count * 12u); q += (size_t)m.vertex_count * 12u;
        memcpy(norm, q, (size_t)m.vertex_count * 12u); q += (size_t)m.vertex_count * 12u;
        memcpy(idx, q, (size_t)m.triangle_count * 12u);
        for (uint32_t i = 0; i < m.triangle_count * 3u; ++i) {
            if (idx[i] >= m.vertex_count) { free(pos); free(norm); free(idx); return fail(p, "mesh index out of bounds"); }
        }
        for (uint32_t i = 0; i < m.vertex_count * 3u; ++i) {
            if (!isfinite(pos[i]) || !isfinite(norm[i])) { free(pos); free(norm); free(idx); return fail(p, "non-finite vertex data"); }
        }
        free(p->positions); free(p->normals); free(p->indices);
        p->positions = pos; p->normals = norm; p->indices = idx;
        p->vertex_count = m.vertex_count; p->triangle_count = m.triangle_count;
        return 0;
    }
    case CMD_SET_MATERIAL: {
        if (h.bytes != sizeof(AethCmdMaterial)) return fail(p, "CMD_SET_MATERIAL payload size invalid");
        AethCmdMaterial m; memcpy(&m, d, sizeof m);
        const float *vals = (const float*)&m;
        for (unsigned i = 0; i < sizeof m / sizeof(float); ++i) if (!isfinite(vals[i])) return fail(p, "non-finite material");
        p->material = m; return 0;
    }
    case CMD_SET_LIGHTS: {
        if (h.bytes < 4) return fail(p, "CMD_SET_LIGHTS truncated count");
        uint32_t count; memcpy(&count, d, 4);
        if (count > AETH_MAX_LIGHTS || h.bytes != 4u + count * (uint32_t)sizeof(AethCmdLight)) return fail(p, "CMD_SET_LIGHTS count/size invalid");
        p->light_count = count;
        if (count) memcpy(p->lights, d + 4, count * sizeof(AethCmdLight));
        return 0;
    }
    case CMD_DRAW_INDEXED: {
        if (h.bytes != sizeof(AethCmdDraw)) return fail(p, "CMD_DRAW_INDEXED payload size invalid");
        if (!p->ready || !p->positions || !p->normals || !p->indices) return fail(p, "draw issued before clear/upload");
        AetherRenderParams r;
        memset(&r, 0, sizeof r);
        r.width = p->width; r.height = p->height;
        r.vertex_count = (int)p->vertex_count; r.index_count = (int)(p->triangle_count * 3u);
        r.light_count = (int)p->light_count; r.cull_mode = p->cull_mode; r.gamma_mode = p->gamma_mode;
        r.positions = p->positions; r.normals = p->normals; r.indices = (const int32_t*)p->indices;
        r.mvp = p->mvp; r.model = p->model; r.normal_matrix = NULL; r.view_pos = p->view_pos;
        r.lights = (const AetherLight*)p->lights; r.material = (const AetherMaterial*)&p->material; r.clear_color = p->clear_color; r.out_rgb = p->rgb;
        p->last_draw_status = aether_render_3d(&r);
        if (p->last_draw_status != 0) {
            snprintf(p->error, sizeof p->error, "native render failed (%d)", p->last_draw_status);
            return -1;
        }
        p->draw_calls++;
        return 0;
    }
    case CMD_YUV_TO_RGB: {
        if (h.bytes < sizeof(AethCmdYuv)) return fail(p, "CMD_YUV_TO_RGB truncated header");
        AethCmdYuv y; memcpy(&y, d, sizeof y);
        if (y.src_w == 0 || y.src_h == 0 || y.src_w > 4096 || y.src_h > 4096 || y.matrix < 0 || y.matrix > 1 || !isfinite(y.gamma) || y.gamma <= 0.0 || y.gamma > 4.0) {
            snprintf(p->error, sizeof p->error, "invalid YUV parameters src=%ux%u dst=%ux%u matrix=%d gamma=%f hbytes=%u sizeof=%u", y.src_w, y.src_h, y.dst_w, y.dst_h, y.matrix, y.gamma, h.bytes, (unsigned)sizeof y);
            return -1;
        }
        size_t plane = (size_t)y.src_w * (size_t)y.src_h;
        if (h.bytes != sizeof y + plane * 3u) return fail(p, "CMD_YUV_TO_RGB plane sizes invalid");
        if (ensure_rgb(p, (int)y.dst_w, (int)y.dst_h)) return -1;
        const uint8_t *yy = d + sizeof y;
        AetherYuvParams q; memset(&q, 0, sizeof q);
        q.y = yy; q.u = yy + plane; q.v = yy + plane * 2u;
        q.src_width = (int)y.src_w; q.src_height = (int)y.src_h;
        q.stride_y = q.stride_u = q.stride_v = (int)y.src_w;
        q.dst_width = (int)y.dst_w; q.dst_height = (int)y.dst_h;
        q.tile_x = 0; q.tile_y = 0; q.tile_width = (int)y.dst_w; q.tile_height = (int)y.dst_h;
        q.out_stride = (int)y.dst_w * 3; q.matrix = (int)y.matrix; q.gamma = y.gamma; q.out_rgb = p->rgb;
        int rc = aether_yuv444_to_rgb_tile(&q);
        if (rc != 0) {
            snprintf(p->error, sizeof p->error, "native YUV kernel failed (%d)", rc);
            return -1;
        }
        p->yuv_frames++;
        return 0;
    }
    case CMD_PRESENT:
        if (h.bytes != sizeof(AethCmdPresent)) return fail(p, "CMD_PRESENT payload size invalid");
        if (!p->ready || !p->rgb) return fail(p, "present issued before a frame exists");
        p->presented_frames++;
        return 0;
    default:
        return fail(p, "unknown GPU command");
    }
}

int aeth_pipeline_execute_stream(AethPipeline *p, const uint8_t *stream, size_t stream_bytes) {
    size_t off = 0;
    while (off < stream_bytes) {
        if (stream_bytes - off < sizeof(AethPacketHeader)) return fail(p, "truncated stream packet header");
        AethPacketHeader h;
        memcpy(&h, stream + off, sizeof h);
        if (h.bytes > 64u * 1024u * 1024u || (size_t)h.bytes > stream_bytes - off - sizeof h) return fail(p, "stream packet exceeds available bytes");
        int rc = aeth_pipeline_apply(p, stream + off, sizeof h + (size_t)h.bytes);
        if (rc) return rc;
        off += sizeof h + (size_t)h.bytes;
    }
    return 0;
}

uint64_t aeth_pipeline_hash(const uint8_t *data, size_t bytes) {
    uint64_t h = UINT64_C(1469598103934665603);
    for (size_t i = 0; i < bytes; ++i) { h ^= data[i]; h *= UINT64_C(1099511628211); }
    return h;
}
