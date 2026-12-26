#define _CRT_SECURE_NO_WARNINGS
#define AETHER_HOOK_EXPORTS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <string.h>
#include "aether_hook_stub.h"

/*
 * Project-local user-mode interception prototype.
 * It refuses foreign/non-project processes, performs NO OpenProcess/WriteProcessMemory/
 * SetWindowsHookEx/CreateRemoteThread, and only redirects this process's own IAT slot for
 * aether_hook_backend_stub inside aether_3d_app.exe.
 */

static HINSTANCE g_dll_instance;
static volatile LONG g_authorized;
static volatile LONG g_forwarded;
static wchar_t g_pipe[256] = L"\\\\.\\pipe\\aether_gpu_ipc";
static void **g_iat_slot;
static void *g_original_target;

__declspec(dllexport) int __cdecl aether_hook_backend_stub(const unsigned char *packet, unsigned int bytes) {
    /* Original stub: local no-op acknowledgement, no virtual GPU traffic. */
    (void)packet; (void)bytes;
    return 0x53545542; /* "STUB" */
}

static int __cdecl hooked_forwarder(const unsigned char *packet, unsigned int bytes) {
    if (InterlockedCompareExchange(&g_authorized, 0, 0) != 1) return -101;
    if (!packet || bytes == 0) return -102;
    HANDLE pipe = INVALID_HANDLE_VALUE;
    for (int i = 0; i < 120; ++i) {
        pipe = CreateFileW(g_pipe, GENERIC_WRITE, 0, NULL, OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, NULL);
        if (pipe != INVALID_HANDLE_VALUE) break;
        if (GetLastError() != ERROR_PIPE_BUSY && GetLastError() != ERROR_FILE_NOT_FOUND) break;
        Sleep(25);
    }
    if (pipe == INVALID_HANDLE_VALUE) return -103;
    DWORD wrote = 0; BOOL ok = WriteFile(pipe, packet, bytes, &wrote, NULL);
    FlushFileBuffers(pipe); CloseHandle(pipe);
    if (!ok || wrote != bytes) return -104;
    InterlockedIncrement(&g_forwarded);
    return (int)wrote;
}

static int patch_iat(void **slot, void *new_target, void **old_target) {
    DWORD oldp = 0;
    if (!VirtualProtect(slot, sizeof(void*), PAGE_READWRITE, &oldp)) return -1;
    if (old_target) *old_target = *slot;
    *slot = new_target;
    DWORD dummy = 0; VirtualProtect(slot, sizeof(void*), oldp, &dummy);
    FlushInstructionCache(GetCurrentProcess(), slot, sizeof(void*));
    return 0;
}

__declspec(dllexport) int __cdecl aether_hook_attach_target(unsigned long pid, unsigned long token, const wchar_t *pipe_name) {
    if ((DWORD)pid != GetCurrentProcessId() || pid == 0) return -2; /* foreign PID always refused */
    if (token != AETHER_HOOK_TOKEN) return -3;
    if (!pipe_name || wcsncmp(pipe_name, L"\\\\.\\pipe\\", 9) != 0 || wcslen(pipe_name) >= 256) return -6;
    wchar_t app[600], dll[600];
    if (!GetModuleFileNameW(NULL, app, 600) || !GetModuleFileNameW(g_dll_instance, dll, 600)) return -4;
    const wchar_t *an = wcsrchr(app, L'\\'), *dn = wcsrchr(dll, L'\\');
    if (!an || !dn || _wcsicmp(an + 1, L"aether_3d_app.exe") != 0) return -4;
    size_t adir = (size_t)(an - app), ddir = (size_t)(dn - dll);
    if (adir != ddir || _wcsnicmp(app, dll, adir) != 0) return -5;
    if (InterlockedCompareExchange(&g_authorized, 0, 0) == 1) return 1;
    wcsncpy(g_pipe, pipe_name, 255); g_pipe[255] = 0;
    /* In-process IAT redirection of this executable's import from this same DLL. */
    unsigned char *base = (unsigned char*)GetModuleHandleW(NULL);
    IMAGE_DOS_HEADER *dos = (IMAGE_DOS_HEADER*)base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return -7;
    IMAGE_NT_HEADERS *nt = (IMAGE_NT_HEADERS*)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE || nt->OptionalHeader.Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC) return -7;
    IMAGE_DATA_DIRECTORY dir = nt->OptionalHeader.DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    if (!dir.VirtualAddress) return -7;
    IMAGE_IMPORT_DESCRIPTOR *imp = (IMAGE_IMPORT_DESCRIPTOR*)(base + dir.VirtualAddress);
    int found = 0;
    for (; imp->Name; ++imp) {
        const char *mod = (const char*)(base + imp->Name);
        if (_stricmp(mod, "aether_hook_stub.dll") != 0) continue;
        IMAGE_THUNK_DATA64 *oft = (IMAGE_THUNK_DATA64*)(base + imp->OriginalFirstThunk);
        IMAGE_THUNK_DATA64 *ft = (IMAGE_THUNK_DATA64*)(base + imp->FirstThunk);
        for (; oft->u1.AddressOfData; ++oft, ++ft) {
            if (IMAGE_SNAP_BY_ORDINAL64(oft->u1.Ordinal)) continue;
            IMAGE_IMPORT_BY_NAME *ibn = (IMAGE_IMPORT_BY_NAME*)(base + (DWORD_PTR)oft->u1.AddressOfData);
            if (strcmp((const char*)ibn->Name, "aether_hook_backend_stub") == 0) {
                g_iat_slot = (void**)&ft->u1.Function;
                if (patch_iat(g_iat_slot, (void*)hooked_forwarder, &g_original_target)) { g_iat_slot = NULL; return -8; }
                found = 1; break;
            }
        }
        if (found) break;
    }
    if (!found) return -8;
    InterlockedExchange(&g_authorized, 1);
    return 1;
}

__declspec(dllexport) int __cdecl aether_hook_detach_target(void) {
    if (!g_iat_slot) { InterlockedExchange(&g_authorized, 0); return 0; }
    InterlockedExchange(&g_authorized, 0);
    DWORD oldp = 0;
    if (!VirtualProtect((LPVOID)g_iat_slot, sizeof(void*), PAGE_READWRITE, &oldp)) return -1;
    *g_iat_slot = g_original_target;
    DWORD dummy = 0; VirtualProtect((LPVOID)g_iat_slot, sizeof(void*), oldp, &dummy);
    FlushInstructionCache(GetCurrentProcess(), (LPCVOID)g_iat_slot, sizeof(void*));
    g_iat_slot = NULL; return 0;
}

__declspec(dllexport) int __cdecl aether_hook_forwarded_count(void) { return (int)InterlockedCompareExchange(&g_forwarded, 0, 0); }
__declspec(dllexport) int __cdecl aether_hook_is_authorized(void) { return (int)InterlockedCompareExchange(&g_authorized, 0, 0); }

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) { g_dll_instance = inst; DisableThreadLibraryCalls(inst); }
    return TRUE;
}
