#pragma once
#include <windows.h>
#include <stdint.h>

#define WM_AETH_OVERLAY_CHANGED (WM_APP + 51)
#define WM_AETH_AI_DONE (WM_APP + 52)

typedef struct {
    HWND main;
    HWND overlay;
    HWND selector;
    RECT region;
    volatile LONG active;
    volatile LONG selecting;
    volatile LONG stop_guard;
    HANDLE guard_thread;
    CRITICAL_SECTION cs;
    uint8_t *frame;
    int frame_w, frame_h;
    uint32_t deliveries;
    int pending_drag;
    POINT drag_anchor;
    RECT pending;
    RECT current_drag;
} AethOverlay;

int aeth_overlay_init(AethOverlay *ov, HWND main);
void aeth_overlay_shutdown(AethOverlay *ov);
int aeth_overlay_deliver(AethOverlay *ov, const uint8_t *rgb, int width, int height, int index);
int aeth_overlay_request_selection(AethOverlay *ov);
void aeth_overlay_release(AethOverlay *ov, const wchar_t *reason);
int aeth_overlay_active(AethOverlay *ov);
uint32_t aeth_overlay_style(AethOverlay *ov);
