#pragma once
#include <windows.h>
int aeth_ui_run(HINSTANCE hi, const wchar_t *out_dir);
int aeth_ui_overlay_selftest(HINSTANCE hi, const wchar_t *out_dir);
int aeth_ui_snapshot(HINSTANCE hi, const wchar_t *bmp_path, const wchar_t *out_dir);
