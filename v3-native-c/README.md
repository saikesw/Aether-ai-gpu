# AETHER GPU Native C · v3.0

> 同级的 v2.0 先完成并实测通过，本工程随后从 v3 起独立实现：**纯 C11 / Win32，无 Python、OpenCV、NumPy 或 PySide6 运行时依赖，也不加载 v2 的 Python DLL**。所有像素由本工程原生的 C11 核心计算；全部 AI 请求由本工程用 WinHTTP 发出。

![本机原生 Win32 UI 自己窗口的截图：真实 AI 验证后状态栏显示耗时、tokens、解析结果](acceptance/native_ui_ai.png)

## 1. 产物

| 产物 | 来源 | 说明 |
|---|---|---|
| `aether_c_gpu.exe` | `src/main.c` 等 | 确定性指令解析/渲染/YUV、PSNR/MAE/一致率、`.aeth` 堆缓存、WinHTTP 多线程 AI、DPAPI、Win32 UI、GDI 覆盖层、最小化守卫、Named Pipe 服务端、DLL 安全自检 |
| `aether_3d_app.exe` | `src/aether_3d_app.c`、`aeth_program.c` | 独立 sender：构造真实二进制 Draw Call 序列，经 Named Pipe 实时发送；`--hook-test` 演示仅本进程 IAT 拦截转发 |
| `aether_hook_stub.dll` | `src/aether_hook_stub.c` | 仅允许同目录 `aether_3d_app.exe` 自己调用的用户态原型；不全局注入、不写注册表、不安装驱动 |
| `driver_iddcx_blueprint/` | 仅源码和文档 | **未编译、未安装**；仅隔离 VM 的未来 IddCx 虚拟显示器蓝图，不是本机可用驱动 |
| `CMakeLists.txt` | 三个用户态目标 | 已用 VS2019 内置 CMake 配置并编译；`driver_iddcx_blueprint` 永不作为构建目标 |

根目录的 exe/dll 与 `build/` 下由 `build.bat` 复制/生成的二进制为同一构建；`acceptance-cmake/` 为 CMake Release 编译产物的独立自检证据。

## 2. 编译、运行、验收命令

```powershell
cd C:\aether-ai-gpu\v3-native-c

# 编译全部用户态产物（自动 call D:\vs2019\VC\Auxiliary\Build\vcvars64.bat；可用 VCTOOLS 指定）
cmd /c build.bat

# 1) 纯本地 selftest：二进制流、真实 C 光栅/YUV、参考 PPM 误差、GDI、堆配额、.aeth 回读
.\aether_c_gpu.exe --selftest --out-dir acceptance

# 2) 真实 Win32 界面
.\aether_c_gpu.exe --ui
#    或运行完自动截图自己窗口（BMP，不抓整个桌面）后退出：
$env:AETH_UI_RUN_AI='1'; .\aether_c_gpu.exe --ui-snapshot --bmp acceptance\native_ui.bmp --out-dir acceptance; Remove-Item Env:AETH_UI_RUN_AI

# 3) 把 .env 中的 key 只临时放进进程环境，用 CryptProtectData 存 DPAPI blob；命令从不回显 key
#    注意：不要把真实 key 写进脚本/README；下面只是从同级 v2 的 .env 读入当前 shell 进程，不打印。
foreach($line in Get-Content ..\aether-ai-gpu\.env -Encoding UTF8){ if($line -match '^\s*AETHER_API_KEY\s*=\s*(.+)$'){ $env:AETHER_API_KEY=$matches[1].Trim() } }
.\aether_c_gpu.exe --store-key
Remove-Item Env:AETHER_API_KEY
#    默认 blob：本 exe 同目录 data\api_key.dpapi（当前 Windows 用户/机器可解密）；已 gitignore。

# 4) 无环境变量 key，使用 DPAPI blob，真实 WinHTTP 并发请求
.\aether_c_gpu.exe --ai-selftest --requests 5 --concurrency 5 --out-dir acceptance
#    --requests 1..1000，--concurrency 1..100；越界 exit 2。可选 AETHER_BASE_URL / AETHER_MODEL / AETHER_API_KEY。

# 5) Named Pipe 实时发送：终端 A 启动虚拟 GPU 服务端，终端 B 启动独立 3D sender
# 终端 A：
.\aether_c_gpu.exe --pipe-server --out acceptance\pipe_direct.ppm --aeth acceptance\pipe_direct.aeth
# 终端 B：
.\aether_3d_app.exe --frames 12 --width 320 --height 240

# 6) 仅限本进程的 IAT 拦截原型（服务端同样用 --pipe-server 监听；先启动 A，再在 B：）
.\aether_3d_app.exe --frames 12 --width 320 --height 240 --hook-test

# 7) 手动选区→二次确认→真实最小化归还自检（会短暂显示自己的窗口，不抓任何桌面像素）
.\aether_c_gpu.exe --overlay-selftest --out-dir acceptance

# 8) 可选 CMake（本机 PATH 无 cmake，以下为 VS2019 内置 cmake；若 shell 同时继承大小写重复代理变量需先清空）
$cmake='D:\vs2019\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe'
cmd /c "set HTTP_PROXY=& set HTTPS_PROXY=& set ALL_PROXY=& set NO_PROXY=& `"$cmake`" -S . -B build-cmake -G `"Visual Studio 16 2019`" -A x64"
cmd /c "set HTTP_PROXY=& set HTTPS_PROXY=& set ALL_PROXY=& set NO_PROXY=& `"$cmake`" --build build-cmake --config Release"
.\build-cmake\bin\Release\aether_c_gpu.exe --selftest --out-dir acceptance-cmake
```

工具链实测 MSVC 2019 x64 `cl 19.29.30133`、Windows SDK 10.0.19041；编译 `/std:c11 /O2 /W3 /utf-8`。仅 SDK 自带 `winbase.h` 宏 C5105 等无害警告；最终 `build.bat` 退出码 0。CMake VS16 2019 x64 配置与 Release 构建退出码 0，它构建的 exe 自检 `acceptance-cmake/selftest_result.txt` 也 PASS。最初的 MSBuild 因运行时环境同时含 `HTTP_PROXY/http_proxy` 大小写重复而报 MSB6001；清空这些继承变量后构建成功，属构建环境而非源码问题。

## 3. 原生模块与数据格式

### 3.1 协议与 GPU 管线

`src/aether_protocol.h` 定义打包小端 `AethPacketHeader { type, bytes }` 与命令：

| 命令 | 载荷与真实动作 |
|---|---|
| `CMD_CLEAR` | 宽/高/gamma/cull/clear color；分配 RGB 帧缓冲并重置状态 |
| `CMD_SET_MVP` | 列主序 16 float MVP + 16 float Model + view_pos；检查 finite |
| `CMD_UPLOAD_VERTICES` | 顶点数/三角形数 + positions float32 + normals float32 + uint32 索引；校验 4096 顶点/8192 三角形护栏、载荷精确长度、finite、索引范围 |
| `CMD_SET_MATERIAL` / `CMD_SET_LIGHTS` | 真实材质八参数；最多 8 方向光，载荷计数/长度校验 |
| `CMD_DRAW_INDEXED` | 用当前完整状态调用 `aether_render_3d`，输出 RGB24；返回内核错误码时管线明确失败 |
| `CMD_YUV_TO_RGB` | Y/U/V 三个全分辨率 uint8 平面，调用 `aether_yuv444_to_rgb_tile`，输出整帧 RGB24 |
| `CMD_PRESENT` | 确认帧有效；服务端在收到它时把当前 RGB 作为一帧写入 `.aeth` 缓存，UI 动画时送显 |

解码器 `aether_pipeline_execute_stream/apply` 不执行假命令；未知命令、截断、超长、payload 不匹配、非法索引/finite 值等都返回负值并带明文错误。`aether_gpu_core.c` 是从本项目 v2 源码复制的独立自包含实现，v3 exe 不导入 `aether_gpu_core.dll`。

`aeth_program.c` 生成真实旋转立方体流：每帧 7 个包（CLEAR、SET_MVP、SET_MATERIAL、SET_LIGHTS、UPLOAD_VERTICES、DRAW_INDEXED、PRESENT），12 帧共 84 包、13,296 字节。独立 `aether_3d_app.exe` 使用同一协议生成并发送，不调用 `aether_c_gpu.exe` 内部函数。

### 3.2 `.aeth` 帧缓存与堆保护

`src/aeth_cache.c`：64 字节头（魔数 `AETH`、版本、宽高、fps_milli、帧数、64-bit index/data offset、payload 字节数），随后 `(frame_count+1)` 个 uint64 偏移，再接连续原始 RGB24 帧。写入 `CreateFileW`，校验后 `FlushFileBuffers`；加载检查文件实际大小、头字段、payload/index 布局、每个偏移精确等于 `i*frame_bytes`，逐帧读入堆缓冲后再次验证。所有帧都在堆，`heap_limit` 在每次添加/加载前强制：超过则拒绝并不增加 `heap_used`。测试：64 KB 配额加一张 320×240 RGB（230,400 B）返回 `-4`、堆使用保持 0；12 帧 2,764,800 B 在 32 MB 配额内成功，保存重开逐帧 `memcmp` 相等；100,000 B 上限重开该多帧文件被拒绝。缓存只存输出帧，参考真值作为独立测试 PPM 留档，不混入运行缓存。

### 3.3 WinHTTP、原生线程与 DPAPI

- `src/aeth_ai.c` 直接使用 `WinHttpOpen/Connect/OpenRequest/SendRequest/ReceiveResponse/QueryDataAvailable/ReadData`，WinHttpCrackUrl 解析 `http(s)` gateway，HTTPS 使用 `WINHTTP_FLAG_SECURE`；完整读取 UTC/UTF-8 JSON 响应。POST JSON 的 model、system/user 文本和请求字段都经 JSON 转义（并用 Python 独立 `json.loads` 查过一个早期未转义 system 导致的 HTTP 400；修复后真 200）。请求包含 `response_format:json_object`、temperature 0、reasoning_effort low、stream false、max_tokens 900。
- 响应解析要求 `choices[0].message.content` 内容中有 `aether.render.draw_frame`、`shading=blinn_phong` 及 vertex=24、triangle=12、lights=3、gamma=1、cull=0；同时提取 usage prompt/completion/total。解析失败、HTTP 非 200、WinHTTP传输错误分别记录并最多重试 2 次（400/401/403 不盲目重试）。模型返回的数字只作**人工解析验证结果**；实际渲染程序的几何/矩阵仍由确定性指令流定义，模型不能注入像素。
- `aeth_ai_run_batch` 用 `CreateThread` 为每个并发槽建原生工作线程，`InterlockedIncrement` 领取请求索引与统计 active/max_active；每个线程/请求各自持有 WinHTTP 会话，不共享 HANDLE。`concurrency` 限制 1–100、线程数不超过请求数；统计在 `WaitForSingleObject` 全部线程结束后聚合，避免提前读未完成结果（开发中发现并修复）。DPAPI 是 `CryptProtectData/CryptUnprotectData`，`CRYPTPROTECT_UI_FORBIDDEN`，保存随机格式密文 blob；key 只存在进程环境/堆的短暂时间，不写日志、不硬编码，读取后 `SecureZeroMemory`。
- C 客户端只消费 OpenAI 兼容的文本工具信封，不传图片；v3 不生成艺术图片。v3 原生 AI 只负责解析/校验；像素由 C11 计算。

### 3.4 Win32 UI / GDI / 授权覆盖层

`src/win32_ui.c` 是真正的经典 Win32 窗（940×720，自行 `WM_PAINT`，真实 `BUTTON` 控件）：

- Render builtin 3D：实际生成并逐包执行 12 帧流，C11 写 RGB24，填堆缓存与 `.aeth`；窗口用 `StretchDIBits` 软件送显。
- AI verify (WinHTTP)：创建后台原生线程，使用 DPAPI 配置发真实请求，`PostMessage(WM_AETH_AI_DONE)` 回 UI；状态栏显示 HTTP、耗时、tries、prompt/completion/total tokens、解析出的 counts/gamma/cull/shading。
- Save .aeth cache：实际校验并写 `acceptance\native_ui_12frames.aeth`。
- Authorize overlay / Revoke / Return to desktop GPU：手动框选授权、释放、归还；最小化撤销。
- `src/overlay.c`：选区为覆盖主屏**可用工作区**（`SPI_GETWORKAREA`，不含任务栏）的真实窗口。第一次按住拖拽产生 pending 矩形，释放后只预览；必须第二次点击或 Enter 才确认；Esc 取消。确认后显示原生分层：`WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOPMOST | WS_EX_TOOLWINDOW`，`WM_NCHITTEST=HTTRANSPARENT`、`WM_MOUSEACTIVATE=MA_NOACTIVATE`，`WM_PAINT` 用 C11 `aether_gdi_present` 绘制缓存帧。UI 140 ms 定时器只从已缓存帧轮播，不调用 AI。
- 最小化双保险：`WM_SIZE(SIZE_MINIMIZED)` 事件即时 `aeth_overlay_release`；独立守卫线程每 30 ms 查 `IsIconic(main)`，隐藏覆盖层并撤销。恢复不重授，因为没有 `WM_SIZE(SIZE_RESTORED)` 再激活逻辑。手动 Revoke/关闭主窗/切换新内容也会归还；无「自动接管」路径。
- GDI 色彩修复同 v2：24-bpp `BI_RGB` 要 BGR，核心先 RGB24→BGR24。最终 `native_ui_ai.png` 由应用自己的 `PrintWindow(hwnd,mem,0)` 从内存 DC 导出 BMP→PNG，无全屏截屏；预览背景像素 (5,12,23) 与预期 UI 深色背景一致，立方体亮面 (255,201,174) 为正确暖色。截图仅用于自有窗口验收。

### 3.5 Named Pipe 服务端与独立 sender

`pipe_server.c` 创建 `\\.\pipe\aether_gpu_ipc`，阻塞接受一个客户端直到断开；按精确 header/payload 读字节流，逐包 `aeth_pipeline_apply`，PRESENT 时向 `.aeth` 堆缓存追加帧。可选写最后帧 PPM 和 `.aeth` 后校验。退出前 `DisconnectNamedPipe`/关闭句柄。`aether_3d_app.exe` 用 `CreateFileW` 重试连接、`WriteFile` 整个二进制流、`FlushFileBuffers` 后关闭；也支持 `--pipe` 自定义路径、`--width/--height/--frames`。

### 3.6 仅本项目的 IAT 拦截原型

`aether_hook_stub.dll` 导出 `aether_hook_backend_stub`（原桩只返回本地 `0x53545542`，不触达虚拟 GPU）、`aether_hook_attach_target(pid, token, pipe)`、detach、计数/授权查询。`attach` 顺序拒绝：

1. pid 不是当前进程/为 0 → `-2`，绝不 OpenProcess/注入其它进程；
2. token 不是编译期项目 token → `-3`；
3. 当前模块映像 basename 不是 `aether_3d_app.exe` → `-4`；
4. DLL 与 exe 不在同一目录（大小写不敏感比较）→ `-5`；
5. pipe 名不合法 → `-6`；解析自己 exe 的 PE Import Directory 失败/IAT 槽找不到 → `-7/-8`。

通过后仅用 `VirtualProtect` 把**本进程** IAT 中来自 `aether_hook_stub.dll` 的 `aether_hook_backend_stub` 槽改为本 DLL 的 forwarder；forwarder 把完整二进制流写到项目 pipe。`detach` 恢复原槽。没有 `SetWindowsHookEx`、远程线程、注册表、全局 DLL、驱动或系统目录写入。安全属性是「仅本项目受控原型」的 allowlist，不是防恶意代码的加密认证；token 是公开编译期常量，不能当密钥。

## 4. 真实验收结果

原始结果：[acceptance/selftest_result.txt](acceptance/selftest_result.txt)、[acceptance/ai_selftest_result.txt](acceptance/ai_selftest_result.txt)、[acceptance/overlay_selftest_result.txt](acceptance/overlay_selftest_result.txt)，以及 `*_server.log`、`.aeth`、`.ppm`。下面是最终交付二进制的实测输出。

### 4.1 纯 C 管线、参考真值与缓存 — `--selftest` exit 0

参考真值是 `tests/ref_cube_320x240.ppm`、`tests/ref_yuv_probe_96x64.ppm`：由 **v2 已实测的独立 NumPy float64 参考实现**离线生成并留档；v3 C 运行时只读 PPM 原始字节，不运行/链接 Python。C 流与它逐字节对比：

| 检查 | PSNR | MAE | 像素一致率（RGB三元组） | 通道一致率 | 最大差 |
|---|---:|---:|---:|---:|---:|
| 320×240 C11 光栅 vs NumPy float64 | ∞（MSE=0） | 0.000000000000 | 100.000000000% | 100.000000000% | 0 |
| 96×64 C11 BT.709 YUV444→RGB vs NumPy float64 | ∞（MSE=0） | 0.000000000000 | 100.000000000% | 100.000000000% | 0 |

- 二进制流执行：`frames=12 draws_total=12 presents=12`，确定性两次运行 FNV1a64 都 `6347b6f6b56d965b`，相同帧字节逐字节相同、MSE0。
- GDI：隐藏真实 STATIC HWND `aether_gdi_present` 返回 **240 行**；修正通道顺序后的 UI 截图又验证了真实 RGB。
- 堆配额：limit 65,536 B、单帧230,400 B → `add_result=-4`、`rejected=1`、`heap_used_after=0`。
- `.aeth`：`cube_12frames.aeth` 2,764,968 文件字节（2,764,800 payload + 64 header + 13×8 offsets），重开 `frame_count=12 width=320 height=240 heap_used=2764800 all_frames_equal=1`；限额100,000 B 重开被拒绝。
- `acceptance/cube_frame00.ppm`（230,415 B）、`yuv_probe.ppm`（18,445 B）为实际输出。 

### 4.2 真实 AI：WinHTTP、DPAPI、并发 — CLI exit 0，最终证据 `ai_selftest_result.txt`

`key_source=Windows_DPAPI_blob`；本次运行前已 `Remove-Item Env:AETHER_API_KEY`，并未硬编码 key。网关 `https://tokenrhythm.studio/v1`、模型 `deepseek-v4.1-flash-1214`，请求 `--requests 5 --concurrency 5`：

| 指标 | 最终实测 |
|---|---:|
| 请求数 / 成功 / 失败 | 5 / 5 / 0 |
| 有效并发槽 / 请求并发设置 | 5 / 5 |
| 实际最高同时 active | **5** |
| 总 attempts（含重试） | 5（全部一次成功 HTTP 200） |
| 总墙钟耗时 | 1,948.746 ms |
| prompt / completion / total tokens | 1,285 / 678 / 1,963 |
| 每请求 latency ms | 1,447.724 / 1,712.133 / 1,948.314 / 1,452.862 / 1,697.770 |
| 每请求 total tokens | 379 / 394 / 461 / 346 / 383 |
| 所有响应解析结果 | tool=`aether.render.draw_frame`, shading=`blinn_phong`, vertex24, triangle12, lights3, gamma1, cull0 |

另外在原生 UI 的按钮路径（不是仅 CLI）用同一 DPAPI blob 实际请求一次，`acceptance/native_ui_ai.png` 状态栏：`AI OK · WinHTTP 200 · 1497 ms · 1 try · tokens 364 (257+107) · parsed 24v 12t 3l gamma1 cull0 blinn_phong`。这是实际 `ui_start_ai` 后台线程完成并由 `WM_AETH_AI_DONE` 更新的文字，不是 PS 的字。网关未提供每请求费用字段给本 C 解析器，因此 v3 只报告可核对的 usage tokens，不杜撰 CNY。

边界：代码路径接受 1–100 并发并拒绝101（实测 exit 2 提示）；真实网络验收覆盖了1路探针与5路并发。未对真实付费网关开100个同时请求，100 是源码线程/并发上限，不等同宣称100路已做真实压力测试。 

### 4.3 Named Pipe 直接发送 — 两端 exit 0

`aether_3d_app.exe --frames 12 --width 320 --height 240`：built stream 13,296 bytes / 84 packets；`pipeline send PASS wrote=13296/13296 bytes packets=84 ok=1`，exit0。服务端 `acceptance/pipe_direct_server.log`：

```
PIPE_SERVER stream received packets=84 bytes=13296 frames=12 draws=12 presents=12 commands(yuv=0) error=none
PIPE_SERVER RESULT PASS frames=12 width=320 height=240 heap_used=2764800 heap_limit=67108864 last_frame_hash=6347b6f6b56d965b
```

落盘 `acceptance/pipe_direct.ppm`（230,415 B）与 `pipe_direct.aeth`（2,764,968 B）。sender 以另一个 OS 进程真实连接；哈希与纯本地 selftest 最后一帧一致，说明协议端到端无损送入了同一 C 核心。 

### 4.4 IAT 受限原型 — PASS，负例也通过

真实 `aether_3d_app.exe --hook-test`（服务端监听中）输出：

- 未 attach：原桩返回 `0x53545542`，没有网络/pipe 流量。
- 错 pid → `-2`；错 token → `-3`；授权仍未开启。
- 正确当前进程 + project token + 同目录映像 → attach `1`、authorized1。调用导入函数现在经被重写的 IAT 进 forwarder，返回 **13,296**（实际写进 pipe 的字节数），forwarded_calls=1。
- detach 后再次调用恢复原桩 `0x53545542`。服务端 `hook_server.log` 与直接发送相同：84 packets、12 frames/draws/presents、hash `6347b6f6b56d965b`、堆 2,764,800/67,108,864，`acceptance/hook_forward.ppm/.aeth` 落盘。
- 另用 Python 进程 `ctypes.CDLL` 加载本 DLL 尝试：foreign pid `-2`；own pid 错 token `-3`；own pid 正确 token 但映像为 `python.exe` → **`-4`**；`aether_hook_is_authorized=0`。这个外部进程拿不到任何 hook 能力。

### 4.5 原生窗口、手动授权、最小化归还 — PASS

`--overlay-selftest` 用真实窗口消息模拟手动拖拽选区，结果（最终 `overlay_selftest_result.txt`）：

- `manual_selector_request=0`，第一次 drag 形成 pending 宽 200，不授权；第二次点击才确认 `overlay_active_after_second_click=1`、`overlay_visible=1`。
- `overlay_exstyle=0x080000a8`，包含 `WS_EX_TRANSPARENT(0x20)|WS_EX_TOOLWINDOW(0x80)|WS_EX_NOACTIVATE(0x08000000)|WS_EX_TOPMOST(0x8)`；style_ok=1。
- 授权矩形实际窗口 `(80,80,200×140)` 与选择一致；工作区 `(0,0,1366×728)` 不含任务栏；确认后已送显1帧。
- 真实 `ShowWindow(main, SW_MINIMIZE)`，消息循环泵+独立守卫线程：覆盖层撤销且 `IsWindowVisible(overlay)=false`，最终实测从调用到释放 **10.058 ms**（本次调度测量；代码同时有事件即时释放和30 ms轮询守卫，不承诺每次固定毫秒值）。
- `ShowWindow(main, SW_RESTORE)` 后 `restore_stays_released=1`，final active=0；没有自动重授。
- UI 按钮/定时器/守卫线程都是实际编译代码；UI 渲染与 AI 按钮路径由真实 `--ui-snapshot` 自抓图和状态文字验收。 

### 4.6 构建与产物

- `build.bat` 生成 `aether_hook_stub.dll` 97,280 B、`aether_hook_stub.lib`、`aether_3d_app.exe`、`aether_c_gpu.exe`（最终大小见根目录/`build/`）。
- CMake Release 产物在 `build-cmake/bin/Release/`，独立运行 CMake 编译的 `aether_c_gpu.exe --selftest --out-dir acceptance-cmake` exit0、PASS；输出在 `acceptance-cmake/`。

## 5. 诚实边界

- **没有安装或编译驱动**：`driver_iddcx_blueprint` 的 C 文件在 `#if0` 文档壳里，不通过 `build.bat`/CMake 编译，没有任何 `.sys`；INF 是模板不能安装。不要启用测试签名或在本机装它。真正 IddCx 核需要 WDK、签名、D3D11 staging、EDID、光标、电源、swapchain lifetime 完整实现并在隔离 VM 验证，本任务明确只交蓝图。
- **不是硬件 GPU**：所有 3D/YUV 是 CPU C11 软件计算，GDI 送显也是软件；没有触达/替换真实显卡，不能接管其它进程窗口或硬件叠加层。用户态覆盖层只覆盖用户手动授权、工作区内矩形，最小化即归还；恢复不重取。Alt-Tab 之外的遮挡/独占全屏/DPI/多显示器可能影响观感，未来可加 per-monitor DPI 支持。
- **纯数学限制**：v3 的 AI 只解析工具信封；v2 的 AI 纯像素推理仅 8×6 三角形并有真实100%证据，不外推到任意场景。v3 不包含生成式艺术/风格/滤镜功能。
- **图像与 YUV**：v3 selftest 的 YUV 探针是确定性合成平面，不是真实照片/视频重建；原画保真真实媒体由 v2 实测。v3 UI 的缓存/图像显示仅 RGB24 软件帧；PNG/JPEG/视频解码不在纯 C v3 范围（v2 Python 负责媒体解码）。 
- **DPAPI/密钥**：blob 绑定当前 Windows 用户/机器，换账户/机器无法解密；本机 `data/api_key.dpapi` 是本地加密状态，不应提交/复制到其它机器。读取时环境变量优先于 DPAPI，是部署选择；运行验收已去除环境变量验证 DPAPI。 
- **Named Pipe** 默认允许本机任意进程连接并提交命令，无 ACL/签名认证；它用于本机虚拟 GPU 原型，不是安全边界，不暴露 TCP/网络。IAT stub 只防误用、不做强认证；仅同目录本工程 exe 使用。
- **并发**：最多 100 个工作线程/会话由源码与参数拒绝边界实现；真实公共网关仅实测 5 并发与单请求，不保证网关不会限流或每次时延/成功数相同。重试只对临时错误，HTTP400等协议/认证错误不重试。
- **缓存**：`.aeth` 是输出原始帧，不含 DPAPI key，不加密图像；文件可被本机用户读取/删除。堆配额是应用保护，不是 OS 内存隔离；损坏/截断文件按校验失败拒绝。
- **v2 vs v3**：两版本独立目录，v3 不导入 v2 DLL/Python；v2 提供更丰富 PySide UI、真实媒体保真、纯数学真实调用证据，v3 提供完全自包含的 C11/Win32 计算/网络/缓存/管道安全原型。二者实测数据分别记录，不把一边的结果冒充另一边。
