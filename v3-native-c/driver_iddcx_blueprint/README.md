# AETHER IddCx virtual display — architecture blueprint only

> **Status: UNCOMPILED REFERENCE SOURCE / DESIGN DOCUMENTATION.**
> This directory is not part of `build.bat`, has no binary, and was not compiled or installed.
> The development PC has no WDK/IddCx headers or test-signing setup and must not be used for a driver.

## Hard safety boundary

- Do **not** install this package on the host, enable Windows test signing, disable Secure Boot, or
  load this driver. A real IddCx package requires WDK matching the target Windows release, a
  WHQL/attestation-signed release path or an isolated disposable VM configured for test signing.
- This blueprint never touches registry keys, boot configuration, signed driver policy, or existing
  display adapters. The shipped v3 user-mode binaries do not depend on it and never install it.
- IddCx is a kernel indirect-display driver. It can create a virtual monitor, not intercept or
  restyle the existing physical GPU's desktop. The project instead exposes a bounded, manually
  authorized topmost GDI overlay in user mode.

## Production path implemented in this repository

`aether_c_gpu.exe` owns a C11 raster/YUV pipeline and a heap-budgeted `.aeth` cache. The Win32 UI
presents RGB24 by `StretchDIBits`/`SetDIBitsToDevice`; the authorized overlay is a topmost,
no-activate, mouse-transparent tool window. The optional Named Pipe sender emits the same command
packets that the software GPU executes. None of those paths require a driver.

## Future VM-only architecture (not built here)

1. **WDF device** — `DriverEntry` calls `WdfDriverCreate`; `EvtDriverDeviceAdd` creates a WDF device
   with `WdfDeviceCreate` and prepares an IddCx device initializer. WDK sample naming changes over
   releases; adapt to the WDK documentation for the target build.
2. **Adapter** — fill `IDDCX_ADAPTER_CAPS` and call `IddCxAdapterInitAsync`. Completion arrives in
   `EVT_IDD_CX_ADAPTER_INIT_FINISHED`; only then create monitors.
3. **Virtual monitor** — fill `IDDCX_MONITOR_INFO` (EDID/preferred mode, monitor type) and call
   `IddCxMonitorCreate`, then `IddCxMonitorStart`. The OS owns mode negotiation.
4. **Swap-chain handoff** — when `EVT_IDD_CX_MONITOR_ASSIGN_SWAPCHAIN` arrives, retain the
   `IDDCX_SWAPCHAIN` handle. On presentation, call `IddCxSwapChainReleaseAndAcquireBuffer`, obtain
   the DXGI surface, copy the desktop image to a staging texture, and return/release the buffer as
   required by the current WDK. `EVT_IDD_CX_MONITOR_UNASSIGN_SWAPCHAIN` stops the pipeline.
5. **Ownership** — the compositor renders the real desktop into the assigned swap chain. AETHER
   would be a sink for a virtual monitor, not a global hook or a transparent tap on the physical
   monitor. Real cursor/hardware-pointer callbacks (`EVT_IDD_CX_MONITOR_SET_DEFAULT_HWCURSOR`,
   `EVT_IDD_CX_MONITOR_SET_CURSOR_SHAPE`) and power-plug notifications are required for a usable
   production driver.

`aether_idd_blueprint.c` is deliberately a comment-heavy API map rather than a pretend complete
driver. `aether_ring_protocol.h` defines the byte layout a VM driver and user-mode service would
share. `aether_idd_blueprint.inf` is an illustrative root-enumerated template only.

## Ring handoff proposal

A user-mode renderer fills RGB24 frames into a shared-memory ring. The kernel driver maps a
separate secure shared section (established by IOCTL, not a user-supplied pointer), validates all
indices and lengths, copies a committed frame into a kernel-owned staging buffer, and converts
RGB→BGRA for the IddCx surface. A release counter returns slots to user mode. Sequence numbers
detect torn frames. The design must validate every IOCTL with `METHOD_BUFFERED` / explicit lengths
and cannot trust user-mode addresses.

Attribution/independence: generic IddCx API names for architectural discussion; no Microsoft WDK
sample source is copied. Not validated against a WDK because none is installed here.
