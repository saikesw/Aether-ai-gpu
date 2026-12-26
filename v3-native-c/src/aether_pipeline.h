#pragma once
#include <stdint.h>
#include "aether_protocol.h"

typedef struct {
    int width, height;
    int ready;
    int gamma_mode, cull_mode;
    float clear_color[3];
    float mvp[16], model[16], view_pos[3];
    uint32_t vertex_count, triangle_count;
    float *positions, *normals;
    uint32_t *indices;
    uint32_t vc_alloc, tc_alloc;
    AethCmdMaterial material;
    uint32_t light_count;
    AethCmdLight lights[AETH_MAX_LIGHTS];
    uint8_t *rgb;
    size_t rgb_bytes;
    int last_draw_status;
    uint32_t draw_calls;
    uint32_t presented_frames;
    uint32_t yuv_frames;
    char error[160];
} AethPipeline;

void aeth_pipeline_init(AethPipeline *p);
void aeth_pipeline_reset(AethPipeline *p);
int aeth_pipeline_apply(AethPipeline *p, const uint8_t *packet, size_t packet_bytes);
int aeth_pipeline_execute_stream(AethPipeline *p, const uint8_t *stream, size_t stream_bytes);
uint64_t aeth_pipeline_hash(const uint8_t *data, size_t bytes);
