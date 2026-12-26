#pragma once
#include <stdint.h>
#ifdef __cplusplus
extern "C" {
#endif
#ifdef AETHER_HOOK_EXPORTS
#define AETH_HOOK_API __declspec(dllexport)
#else
#define AETH_HOOK_API __declspec(dllimport)
#endif
#define AETHER_HOOK_TOKEN 0x41334448u
AETH_HOOK_API int __cdecl aether_hook_backend_stub(const unsigned char *packet, unsigned int bytes);
AETH_HOOK_API int __cdecl aether_hook_attach_target(unsigned long pid, unsigned long token, const wchar_t *pipe_name);
AETH_HOOK_API int __cdecl aether_hook_detach_target(void);
AETH_HOOK_API int __cdecl aether_hook_forwarded_count(void);
AETH_HOOK_API int __cdecl aether_hook_is_authorized(void);
#ifdef __cplusplus
}
#endif
