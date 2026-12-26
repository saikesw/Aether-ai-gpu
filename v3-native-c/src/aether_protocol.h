#pragma once
#include <stdint.h>

/* AETHER native wire protocol v1. Little-endian x64, packed structs on the wire. */
#define AETH_PIPE_NAME L"\\\\.\\pipe\\aether_gpu_ipc"
#define AETH_PROTOCOL_VERSION 1u
#define AETH_MAX_VERTICES 4096u
#define AETH_MAX_TRIANGLES 8192u
#define AETH_MAX_LIGHTS 8u

#pragma pack(push, 1)
typedef struct {
    uint32_t type;
    uint32_t bytes;
} AethPacketHeader;

enum AethCommand {
    CMD_CLEAR = 1,
    CMD_SET_MVP = 2,
    CMD_UPLOAD_VERTICES = 3,
    CMD_DRAW_INDEXED = 4,
    CMD_YUV_TO_RGB = 5,
    CMD_PRESENT = 6,
    CMD_SET_MATERIAL = 7,
    CMD_SET_LIGHTS = 8
};

typedef struct {
    int32_t width, height, gamma_mode, cull_mode;
    float clear_color[3];
} AethCmdClear;

typedef struct {
    float mvp[16];       /* column-major */
    float model[16];     /* column-major */
    float view_pos[3];
} AethCmdTransform;

typedef struct {
    uint32_t vertex_count;
    uint32_t triangle_count;
    /* followed by float pos[vc*3], float normal[vc*3], uint32 indices[tc*3] */
} AethCmdMesh;

typedef struct {
    uint32_t flags;
    float reserved[3];
} AethCmdDraw;

typedef struct {
    uint32_t src_w, src_h, dst_w, dst_h;
    int32_t matrix;
    double gamma;
    /* followed by Y, U, V full-resolution uint8 planes src_w*src_h each */
} AethCmdYuv;

typedef struct {
    float base_color[3], ambient, diffuse, specular, shininess, emissive;
} AethCmdMaterial;

typedef struct {
    float direction[3], color[3], intensity, pad;
} AethCmdLight;

typedef struct {
    uint32_t flags, reserved;
} AethCmdPresent;
#pragma pack(pop)

typedef struct {
    uint8_t *data;
    size_t size;
    size_t capacity;
} AethBytes;

static __inline int aeth_bytes_reserve(AethBytes *b, size_t extra) {
    if (b->size + extra <= b->capacity) return 0;
    size_t cap = b->capacity ? b->capacity : 4096;
    while (cap < b->size + extra) cap *= 2;
    uint8_t *p = (uint8_t*)realloc(b->data, cap);
    if (!p) return -1;
    b->data = p;
    b->capacity = cap;
    return 0;
}

static __inline int aeth_packet_put(AethBytes *b, uint32_t type, const void *payload, uint32_t bytes) {
    AethPacketHeader h;
    h.type = type; h.bytes = bytes;
    if (aeth_bytes_reserve(b, sizeof h + bytes)) return -1;
    memcpy(b->data + b->size, &h, sizeof h);
    b->size += sizeof h;
    if (bytes) memcpy(b->data + b->size, payload, bytes);
    b->size += bytes;
    return 0;
}

static __inline void aeth_bytes_free(AethBytes *b) {
    free(b->data); b->data = NULL; b->size = b->capacity = 0;
}
