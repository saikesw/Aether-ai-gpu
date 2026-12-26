#define _CRT_SECURE_NO_WARNINGS
#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "aeth_program.h"
#include "aether_hook_stub.h"

static int contains(const wchar_t *a, const wchar_t *b) { return wcscmp(a, b) == 0; }

int wmain(int argc, wchar_t **argv) {
    int width = 320, height = 240, frames = 12, hook_test = 0;
    const wchar_t *pipe = AETH_PIPE_NAME;
    for (int i = 1; i < argc; ++i) {
        if (contains(argv[i], L"--frames") && i + 1 < argc) frames = _wtoi(argv[++i]);
        else if (contains(argv[i], L"--width") && i + 1 < argc) width = _wtoi(argv[++i]);
        else if (contains(argv[i], L"--height") && i + 1 < argc) height = _wtoi(argv[++i]);
        else if (contains(argv[i], L"--pipe") && i + 1 < argc) pipe = argv[++i];
        else if (contains(argv[i], L"--hook-test")) hook_test = 1;
    }
    AethBytes stream = {0};
    if (aeth_program_build_cube(&stream, width, height, frames)) { printf("aether_3d_app: invalid stream parameters\n"); return 1; }
    size_t packets = 0, off = 0; while (off + sizeof(AethPacketHeader) <= stream.size) { AethPacketHeader h; memcpy(&h, stream.data + off, sizeof h); packets++; off += sizeof h + h.bytes; }
    printf("aether_3d_app: built %d frame(s) %dx%d, binary stream bytes=%zu packets=%zu protocol=v1\n", frames, width, height, stream.size, packets);
    if (hook_test) {
        int original = aether_hook_backend_stub(stream.data, (unsigned int)stream.size);
        printf("HOOK_ORIGINAL_BEFORE_ATTACH=0x%08x (local stub acknowledgement, no GPU traffic)\n", (unsigned)original);
        int wrong_pid = aether_hook_attach_target(GetCurrentProcessId() + 4, AETHER_HOOK_TOKEN, pipe);
        int wrong_token = aether_hook_attach_target(GetCurrentProcessId(), 0x12345678u, pipe);
        printf("HOOK_DENY wrong_pid=%d wrong_token=%d authorized_after_denials=%d\n", wrong_pid, wrong_token, aether_hook_is_authorized());
        int attached = aether_hook_attach_target(GetCurrentProcessId(), AETHER_HOOK_TOKEN, pipe);
        printf("HOOK_ATTACH_OWN_TARGET pid=%lu result=%d authorized=%d\n", (unsigned long)GetCurrentProcessId(), attached, aether_hook_is_authorized());
        int forwarded = aether_hook_backend_stub(stream.data, (unsigned int)stream.size);
        printf("HOOK_AFTER_IAT_REDIRECT result=%d forwarded_calls=%d (positive result is bytes delivered to virtual GPU pipe)\n", forwarded, aether_hook_forwarded_count());
        int detached = aether_hook_detach_target();
        int restored = aether_hook_backend_stub(stream.data, (unsigned int)stream.size);
        printf("HOOK_DETACH result=%d restored_original=0x%08x forwarded_calls=%d\n", detached, (unsigned)restored, aether_hook_forwarded_count());
        int ok = original == 0x53545542 && wrong_pid == -2 && wrong_token == -3 && attached == 1 && forwarded == (int)stream.size && detached == 0 && restored == 0x53545542;
        printf("HOOK_TEST %s\n", ok ? "PASS" : "FAIL");
        aeth_bytes_free(&stream); return ok ? 0 : 3;
    }
    HANDLE h = INVALID_HANDLE_VALUE;
    for (int i = 0; i < 200; ++i) {
        h = CreateFileW(pipe, GENERIC_WRITE, 0, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (h != INVALID_HANDLE_VALUE) break;
        if (GetLastError() != ERROR_PIPE_BUSY && GetLastError() != ERROR_FILE_NOT_FOUND) break;
        Sleep(25);
    }
    if (h == INVALID_HANDLE_VALUE) { printf("aether_3d_app: cannot connect to %ls (Win32 error %lu). Start aether_c_gpu.exe --pipe-server first.\n", pipe, GetLastError()); aeth_bytes_free(&stream); return 2; }
    DWORD wrote = 0; BOOL ok = WriteFile(h, stream.data, (DWORD)stream.size, &wrote, NULL);
    FlushFileBuffers(h); CloseHandle(h);
    int delivered = (ok != 0 && wrote == stream.size) ? 1 : 0;
    printf("aether_3d_app: pipeline send %s wrote=%lu/%zu bytes packets=%zu ok=%d\n", delivered ? "PASS" : "FAIL", (unsigned long)wrote, stream.size, packets, (int)ok);
    aeth_bytes_free(&stream);
    if (!delivered) return 4;
    return 0;
}
