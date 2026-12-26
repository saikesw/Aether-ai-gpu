#define _CRT_SECURE_NO_WARNINGS
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "overlay.h"
#include "aether_gpu_core.h"

#define AETH_OVERLAY_CLASS L"AetherAuthorizedOverlayWnd"
#define AETH_SELECTOR_CLASS L"AetherAuthorizedSelectorWnd"

static AethOverlay *g_active_overlay = NULL;
static const wchar_t *AETH_SEL_HINT = L"Drag a rectangle inside the work area, then click again or press Enter to authorize. Esc cancels. Taskbar is excluded.";

static void notify_main(AethOverlay *ov) { if (ov->main) PostMessageW(ov->main, WM_AETH_OVERLAY_CHANGED, (WPARAM)ov->active, (LPARAM)ov->deliveries); }

static void update_frame(AethOverlay *ov, const uint8_t *rgb, int w, int h) {
    if (!rgb || w <= 0 || h <= 0 || w > 4096 || h > 4096) return;
    size_t n = (size_t)w * (size_t)h * 3u;
    EnterCriticalSection(&ov->cs);
    uint8_t *copy = (uint8_t*)malloc(n);
    if (copy) { memcpy(copy, rgb, n); free(ov->frame); ov->frame = copy; ov->frame_w = w; ov->frame_h = h; }
    LeaveCriticalSection(&ov->cs);
}

static LRESULT CALLBACK overlay_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    AethOverlay *ov = g_active_overlay;
    switch (msg) {
    case WM_ERASEBKGND: return 1;
    case WM_MOUSEACTIVATE: return MA_NOACTIVATE;
    case WM_NCHITTEST: return HTTRANSPARENT;
    case WM_PAINT: {
        PAINTSTRUCT ps; HDC hdc = BeginPaint(hwnd, &ps);
        if (ov) {
            EnterCriticalSection(&ov->cs);
            RECT rc; GetClientRect(hwnd, &rc);
            if (ov->frame) aether_gdi_present(hwnd, ov->frame, ov->frame_w, ov->frame_h, 0, 0, rc.right, rc.bottom);
            else { HBRUSH b = CreateSolidBrush(RGB(4, 8, 15)); FillRect(hdc, &rc, b); DeleteObject(b); }
            LeaveCriticalSection(&ov->cs);
        }
        EndPaint(hwnd, &ps); return 0;
    }
    default: return DefWindowProcW(hwnd, msg, wp, lp);
    }
}

static void draw_selector(HWND hwnd, HDC dc, AethOverlay *ov) {
    RECT client; GetClientRect(hwnd, &client);
    HBRUSH dim = CreateSolidBrush(RGB(5, 10, 20)); FillRect(dc, &client, dim); DeleteObject(dim);
    RECT work; SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
    POINT origin = {0, 0}; ClientToScreen(hwnd, &origin);
    OffsetRect(&work, -origin.x, -origin.y);
    HPEN wp = CreatePen(PS_SOLID, 1, RGB(70, 120, 150)); HBRUSH transparent = (HBRUSH)GetStockObject(NULL_BRUSH);
    HGDIOBJ op = SelectObject(dc, wp); HGDIOBJ ob = SelectObject(dc, transparent);
    Rectangle(dc, work.left, work.top, work.right, work.bottom);
    SelectObject(dc, op); SelectObject(dc, ob); DeleteObject(wp);
    RECT r = ov->pending_drag ? ov->current_drag : ov->pending;
    if (r.right > r.left && r.bottom > r.top) {
        HBRUSH b = CreateSolidBrush(RGB(16, 82, 98)); HPEN p = CreatePen(PS_SOLID, 2, RGB(64, 231, 255));
        HGDIOBJ oldb = SelectObject(dc, b), oldp = SelectObject(dc, p);
        Rectangle(dc, r.left, r.top, r.right, r.bottom);
        SelectObject(dc, oldb); SelectObject(dc, oldp); DeleteObject(b); DeleteObject(p);
    }
    SetBkMode(dc, TRANSPARENT); SetTextColor(dc, RGB(225, 246, 255));
    HFONT f = CreateFontW(-22, 0, 0, 0, FW_SEMIBOLD, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, CLEARTYPE_QUALITY, DEFAULT_PITCH, L"Segoe UI");
    HFONT of = (HFONT)SelectObject(dc, f);
    RECT text = {work.left + 24, work.top + 20, work.right - 24, work.top + 54};
    DrawTextW(dc, ov->pending_drag ? L"AETHER authorized overlay  ·  Release to preview rectangle" :
        (ov->pending.right > ov->pending.left ? L"AETHER authorized overlay  ·  Click again or press Enter to confirm" : L"AETHER authorized overlay  ·  Drag to select a rectangle"), -1, &text, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);
    SelectObject(dc, of); DeleteObject(f);
    SetTextColor(dc, RGB(136, 170, 196)); RECT hint = {work.left + 24, work.top + 52, work.right - 24, work.top + 78};
    DrawTextW(dc, AETH_SEL_HINT, -1, &hint, DT_LEFT | DT_SINGLELINE | DT_END_ELLIPSIS);
    wchar_t coords[160]; _snwprintf_s(coords, 160, _TRUNCATE, L"x=%ld  y=%ld  w=%ld  h=%ld   work area %ld×%ld", r.left + origin.x, r.top + origin.y, r.right - r.left, r.bottom - r.top, work.right, work.bottom);
    SetTextColor(dc, RGB(100, 225, 238)); RECT cr = {work.left + 24, work.top + 78, work.right - 24, work.top + 102}; DrawTextW(dc, coords, -1, &cr, DT_LEFT | DT_SINGLELINE);
}

static LRESULT CALLBACK selector_proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
    AethOverlay *ov = g_active_overlay;
    if (!ov) return DefWindowProcW(hwnd, msg, wp, lp);
    switch (msg) {
    case WM_ERASEBKGND: return 1;
    case WM_PAINT: {
        PAINTSTRUCT ps; HDC dc = BeginPaint(hwnd, &ps); draw_selector(hwnd, dc, ov); EndPaint(hwnd, &ps); return 0;
    }
    case WM_LBUTTONDOWN:
        if (!ov->pending_drag) { ov->drag_anchor.x = (short)LOWORD(lp); ov->drag_anchor.y = (short)HIWORD(lp); ov->pending_drag = 1; ov->current_drag = (RECT){ov->drag_anchor.x, ov->drag_anchor.y, ov->drag_anchor.x, ov->drag_anchor.y}; }
        SetCapture(hwnd); return 0;
    case WM_MOUSEMOVE:
        if (ov->pending_drag) { int x=(short)LOWORD(lp), y=(short)HIWORD(lp); ov->current_drag.left=ov->drag_anchor.x<x?ov->drag_anchor.x:x; ov->current_drag.right=ov->drag_anchor.x>x?ov->drag_anchor.x:x; ov->current_drag.top=ov->drag_anchor.y<y?ov->drag_anchor.y:y; ov->current_drag.bottom=ov->drag_anchor.y>y?ov->drag_anchor.y:y; InvalidateRect(hwnd,NULL,FALSE); }
        return 0;
    case WM_LBUTTONUP:
        if (ov->pending_drag) {
            ReleaseCapture(); ov->pending_drag = 0;
            if ((ov->current_drag.right - ov->current_drag.left) >= 64 && (ov->current_drag.bottom - ov->current_drag.top) >= 64) { ov->pending = ov->current_drag; InvalidateRect(hwnd,NULL,FALSE); }
        } else if (ov->pending.right - ov->pending.left >= 64 && ov->pending.bottom - ov->pending.top >= 64) {
            /* Second explicit user click confirms. */
            POINT origin = {0,0}; ClientToScreen(hwnd, &origin); RECT work; SystemParametersInfoW(SPI_GETWORKAREA,0,&work,0);
            RECT absr = {ov->pending.left + origin.x, ov->pending.top + origin.y, ov->pending.right + origin.x, ov->pending.bottom + origin.y};
            if (absr.left >= work.left && absr.top >= work.top && absr.right <= work.right && absr.bottom <= work.bottom && absr.right > absr.left && absr.bottom > absr.top) {
                EnterCriticalSection(&ov->cs); ov->region = absr; ov->deliveries = 0; LeaveCriticalSection(&ov->cs);
                SetWindowPos(ov->overlay, HWND_TOPMOST, absr.left, absr.top, absr.right - absr.left, absr.bottom - absr.top, SWP_SHOWWINDOW | SWP_NOACTIVATE);
                InterlockedExchange(&ov->active, 1);
                ShowWindow(hwnd, SW_HIDE); DestroyWindow(hwnd); ov->selector = NULL; InterlockedExchange(&ov->selecting, 0);
                InvalidateRect(ov->overlay, NULL, FALSE); UpdateWindow(ov->overlay); notify_main(ov);
            }
        }
        return 0;
    case WM_KEYDOWN:
        if (wp == VK_ESCAPE) { ShowWindow(hwnd, SW_HIDE); DestroyWindow(hwnd); ov->selector = NULL; InterlockedExchange(&ov->selecting, 0); notify_main(ov); }
        if (wp == VK_RETURN && ov->pending.right > ov->pending.left) { ov->pending_drag = 0; SendMessageW(hwnd, WM_LBUTTONUP, 0, 0); }
        return 0;
    case WM_DESTROY: ReleaseCapture(); return 0;
    default: return DefWindowProcW(hwnd, msg, wp, lp);
    }
}

static void register_classes(HINSTANCE hi) {
    WNDCLASSW wc; memset(&wc, 0, sizeof wc);
    wc.hInstance = hi; wc.hCursor = LoadCursor(NULL, IDC_ARROW); wc.lpszClassName = AETH_OVERLAY_CLASS; wc.lpfnWndProc = overlay_proc;
    RegisterClassW(&wc);
    wc.lpszClassName = AETH_SELECTOR_CLASS; wc.lpfnWndProc = selector_proc; RegisterClassW(&wc);
}

static DWORD WINAPI guard_proc(LPVOID arg) {
    AethOverlay *ov = (AethOverlay*)arg;
    while (!InterlockedCompareExchange(&ov->stop_guard, 0, 0)) {
        if (InterlockedCompareExchange(&ov->active, 0, 0) && ov->main && IsIconic(ov->main)) {
            aeth_overlay_release(ov, L"Minimize guard: IsIconic(main) detected; overlay hidden and grant revoked");
        }
        Sleep(30);
    }
    return 0;
}

int aeth_overlay_init(AethOverlay *ov, HWND main) {
    memset(ov, 0, sizeof *ov); ov->main = main; InitializeCriticalSection(&ov->cs); ov->active = 0;
    register_classes((HINSTANCE)GetWindowLongPtrW(main, GWLP_HINSTANCE));
    DWORD ex = WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
    ov->overlay = CreateWindowExW(ex, AETH_OVERLAY_CLASS, L"AETHER authorized software overlay", WS_POPUP, 0, 0, 10, 10, main, NULL, (HINSTANCE)GetWindowLongPtrW(main, GWLP_HINSTANCE), NULL);
    if (!ov->overlay) { DeleteCriticalSection(&ov->cs); return -1; }
    g_active_overlay = ov;
    ov->guard_thread = CreateThread(NULL, 0, guard_proc, ov, 0, NULL);
    return ov->guard_thread ? 0 : -1;
}

void aeth_overlay_release(AethOverlay *ov, const wchar_t *reason) {
    (void)reason;
    LONG was = InterlockedExchange(&ov->active, 0);
    if (ov->overlay) ShowWindow(ov->overlay, SW_HIDE);
    if (ov->selector) { ShowWindow(ov->selector, SW_HIDE); }
    if (was) notify_main(ov);
}

void aeth_overlay_shutdown(AethOverlay *ov) {
    InterlockedExchange(&ov->stop_guard, 1);
    aeth_overlay_release(ov, L"shutdown");
    if (ov->guard_thread) { WaitForSingleObject(ov->guard_thread, 1000); CloseHandle(ov->guard_thread); ov->guard_thread = NULL; }
    if (ov->selector) DestroyWindow(ov->selector);
    if (ov->overlay) DestroyWindow(ov->overlay);
    free(ov->frame); ov->frame = NULL; g_active_overlay = NULL;
    DeleteCriticalSection(&ov->cs);
}

int aeth_overlay_deliver(AethOverlay *ov, const uint8_t *rgb, int width, int height, int index) {
    (void)index;
    if (!ov->active) { update_frame(ov, rgb, width, height); return 0; }
    if (ov->main && (IsIconic(ov->main) || !IsWindowVisible(ov->main))) { aeth_overlay_release(ov, L"minimized or hidden main"); return 0; }
    update_frame(ov, rgb, width, height);
    EnterCriticalSection(&ov->cs); ov->deliveries++; LeaveCriticalSection(&ov->cs);
    InvalidateRect(ov->overlay, NULL, FALSE); UpdateWindow(ov->overlay);
    notify_main(ov);
    return 1;
}

int aeth_overlay_request_selection(AethOverlay *ov) {
    if (!ov->frame) return -1;
    if (ov->active) return -2;
    if (ov->selecting) return -3;
    if (ov->main && (IsIconic(ov->main) || !IsWindowVisible(ov->main))) return -4;
    RECT work; SystemParametersInfoW(SPI_GETWORKAREA, 0, &work, 0);
    ov->pending = (RECT){0,0,0,0}; ov->pending_drag = 0;
    DWORD ex = WS_EX_TOPMOST | WS_EX_TOOLWINDOW;
    ov->selector = CreateWindowExW(ex, AETH_SELECTOR_CLASS, L"AETHER manual region selector", WS_POPUP | WS_VISIBLE, work.left, work.top, work.right - work.left, work.bottom - work.top, NULL, NULL, (HINSTANCE)GetWindowLongPtrW(ov->main, GWLP_HINSTANCE), NULL);
    if (!ov->selector) return -5;
    InterlockedExchange(&ov->selecting, 1);
    SetForegroundWindow(ov->selector); SetFocus(ov->selector); InvalidateRect(ov->selector, NULL, TRUE);
    return 0;
}

int aeth_overlay_active(AethOverlay *ov) { return (int)InterlockedCompareExchange(&ov->active, 0, 0); }

uint32_t aeth_overlay_style(AethOverlay *ov) {
    LONG_PTR ex = ov->overlay ? GetWindowLongPtrW(ov->overlay, GWL_EXSTYLE) : 0;
    return (uint32_t)ex;
}
