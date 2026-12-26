#pragma once
/*
 * VM-only shared ring layout proposal. This is a documentation header, not a kernel ABI that has
 * been compiled or tested. Both producer and consumer would compile the same size-checked header.
 */
#include <stdint.h>
#define AETH_RING_MAGIC 0x41455448u /* AETH */
#define AETH_RING_VERSION 1u
#define AETH_RING_SLOTS 3u
#pragma pack(push, 1)
typedef struct {
    uint32_t slot_state;       /* FREE, PRODUCER_READY, CONSUMER_HOLDING, RELEASED */
    uint32_t generation;
    uint32_t sequence;
    uint32_t width, height, stride, format; /* RGB24 top-down for initial design */
    uint64_t payload_offset;   /* relative to mapped mapping base, validated in kernel */
    uint64_t payload_bytes;
    uint64_t checksum;         /* FNV-1a proposal; not a security MAC */
} AethRingSlot;
typedef struct {
    uint32_t magic, version, slot_count, header_bytes;
    uint32_t width, height, fps_milli, flags;
    uint64_t mapping_bytes;
    AethRingSlot slots[AETH_RING_SLOTS];
    uint32_t producer_sequence;
    uint32_t consumer_sequence;
} AethDisplayRing;
#pragma pack(pop)
/*
 * Kernel rules for a future VM driver:
 *  - IOCTL probe allocates/maps with ProbeForRead/Write and rejects overflow or wrong sizes.
 *  - Every slot offset must stay inside mapping_bytes and align correctly.
 *  - Copy only a PRODUCER_READY generation; publish RELEASED with an interlocked sequence update.
 *  - Convert RGB24 to BGRA/RGBA with a real D3D11 staging texture; never dereference user pointers.
 *  - A timeout or malformed ring keeps the last valid OS-rendered desktop frame visible.
 */
