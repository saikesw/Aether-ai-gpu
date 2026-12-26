# AETHER 架构说明

本文描述仓库中实际存在并经过测试的两代实现。设计动机见 [VISION.md](VISION.md)；原始实测数据见 [ACCEPTANCE.md](ACCEPTANCE.md)；操作命令与更细的模块说明见两个子项目 README。

## 1. 全局视图

```text
┌──────────────────────────── v2-python-studio ────────────────────────────┐
│ PySide6 自绘 UI（main_window / small_screen / dialogs / widgets）          │
│        │ snapshot / frame / reference / metrics                           │
│ RenderEngine（后台线程 asyncio TaskGroup + 有界并发）                       │
│        ├── AetherModelClient（httpx AsyncClient，真实 OpenAI 兼容网关）     │
│        ├── gpu_ir / schema / prompts（确定性指令与工具信封校验）             │
│        ├── native_gpu.py → native_core/aether_gpu_core.dll（MSVC C11）      │
│        ├── reference.py（独立 NumPy float64 光栅与 YUV 解码）               │
│        └── FrameStore（RAM/Disk 原子输出帧 + 参考帧 + manifest）            │
│                 │                                                         │
│ CachedPlayback（零 AI 回放）   TakeoverController（手动授权/最小化归还）    │
└───────────────────────────────────────────────────────────────────────────┘

┌──────────────────────────── v3-native-c ─────────────────────────────────┐
│ aether_c_gpu.exe                                                          │
│  ├─ main.c CLI / selftests                                                │
│  ├─ aether_pipeline.c 二进制命令状态机 → aether_gpu_core.c C11 内核        │
│  ├─ aeth_cache.c 堆配额 + .aeth 连续帧缓存                                 │
│  ├─ aeth_ai.c WinHTTP + CreateThread 并发 + CryptProtectData DPAPI         │
│  ├─ win32_ui.c 经典 Win32 窗 + GDI + 原生线程 AI 回调                      │
│  ├─ overlay.c 手动选区/二次确认/顶置覆盖层/最小化守卫                      │
│  └─ pipe_server.c \\.\pipe\aether_gpu_ipc 服务端                          │
│ aether_3d_app.exe ── 写二进制命令流 ──▶ Named Pipe ──▶ aether_c_gpu.exe     │
│ aether_hook_stub.dll ── 仅同目录目标进程的受控 IAT 重定向原型              │
│ driver_iddcx_blueprint/ ── 未编译、未安装的 VM 研究文档/源码壳              │
└───────────────────────────────────────────────────────────────────────────┘
```

两代之间没有运行时依赖。v3 的 `src/aether_gpu_core.c` 是从 v2 `native_core/aether_gpu_core.c` 复制的自包含源码；v3 构建不链接 v2 DLL，也不调用 Python。

## 2. v2.0 模块责任

| 路径（位于 `v2-python-studio/`） | 责任 | 关键不变量 |
|---|---|---|
| `native_core/aether_gpu_core.c/.h` | C11 3D 光栅、YUV444→RGB tile、GDI present | 输入尺寸/索引范围校验；错误返回负码；GDI 显式 RGB→BGR；无艺术滤镜分支 |
| `aether/core/native_gpu.py` | ctypes ABI 包装与前置校验 | 缓冲长度、法线长度、索引越界、矩阵 finite/size；DLL 缺失明确报错 |
| `aether/core/gpu_ir.py` | 内置网格、OBJ/JSON/AEGP 解析、程序封装 | 规范化只是几何适配；畸形流拒绝；AEGP 长度边界检查 |
| `aether/core/schema.py` | 工具协议、模式常量、纯数学像素解析 | 工具名/帧号/计数/模式必须匹配；媒体 gamma 固定 1.0；无艺术风格枚举 |
| `aether/core/prompts.py` | 确定性解析提示、纯数学说明 | 不允许模型改参数、加滤镜；输出严格单 JSON 信封 |
| `aether/core/pixel_ops.py` | 原始 RGB → BT.709 limited 8-bit YUV444p | 仅颜色空间表示，不做风格处理 |
| `aether/core/reference.py` | 独立 float64 光栅/YUV 解码/误差指标 | 不调用 C；零 MSE 返回 `psnr_db=None`；多帧 PSNR 用总平均 MSE |
| `aether/core/ai_client.py` | 异步 OpenAI 兼容请求、usage、重试 | `trust_env=False` 避免代理环境干扰；真实响应 usage 汇总 |
| `aether/core/engine.py` | 任务编排、并发、暂停/取消、指标聚合、封存 | 单任务 guard；每帧校验工具信封后才执行；失败/取消清理；缓存完成才 completed |
| `aether/core/cache.py` | FrameStore RAM/Disk、参考帧、manifest、库管理 | 原子临时文件替换；输出+参考双份预算；读回校验；读取返回独立副本 |
| `aether/core/playback.py` | 缓存时间轴回放 | 只读 FrameStore；锚点时间防漂移；循环相位连续；绝不调用 AI |
| `aether/core/media.py` | 图片/视频原始帧加载与采样 | 最长边护栏；超过最大帧数时均匀采样并保持时长；不生成艺术场景 |
| `aether/core/overlay.py` | 选区窗口、顶置工具覆盖层、授权状态机 | 默认不接管；手动确认；60 ms `IsIconic` 守卫；最小化立即释放；恢复不重授 |
| `aether/core/desktop_fill.py` | 已授权矩形采集→YUV→C11 分块回填 | 只读用户授权矩形；从 QImage 缓冲复制脱离所有权；C vs 独立参考误差 |
| `aether/ui/*` | 自绘主题、控件、小屏、遥测、设置/指令/缓存库对话框 | 三视图、实时指标；界面文案不把工具模式宣传为 AI 生像素 |
| `tests/*`、`tools/*` | 自动化、真实 API 验收、自产截图、示例指令导出 | 测试无需真实 key；真实验收脚本另跑并写可追溯 JSON |

## 3. 三条数据流

### 3.1 工具模式 · 3D Draw Call

1. `load_program_asset(program)` 用 C11 内核光栅首帧作为真实指令预览，不生成艺术图。
2. Engine 对每帧启动异步 worker；`draw_packet_text()` 构造权威参数文本：尺寸、gamma/cull、顶点/三角形/光源计数、材质、光源、列主序 MVP/Model、view_pos。
3. 模型返回 `aether.render.draw_frame` JSON。`normalize_tool_call()` 校验工具名、帧号、shading、计数与模式；不合法重试一次后失败。
4. `native_gpu.render_3d()` 调 DLL；`reference.render_3d_reference()` 独立重算。
5. `compare_rgb()` 算指标；输出帧/参考帧分别写入 FrameStore；工具 trace 写入 metadata；完成后 finalize 读回并封存。

一帧一个 Draw Call 是 v2 的明确边界；多 draw 合帧未在 v2 实现。C 内核没有近裁剪面三角形裁剪，任一顶点 `w` 过小会被跳过，复杂几何需上层处理。

### 3.2 工具模式 · 原画保真媒体

1. OpenCV/Pillow 解码视频或图片到原始 RGB24（最长边护栏）。
2. worker 把该帧编码为三张全分辨率 YUV444p uint8 平面（BT.709 limited，全范围 16–235/16–240）。
3. 模型仅校验并返回 `aether.render.yuv444_frame` 信封（格式/色域/范围/尺寸/gamma=1）。
4. C11 tile 内核重建 RGB24；独立 NumPy 参考对同一平面重建。
5. 保存两套帧与两层指标：C vs 参考；验收脚本另算输出 vs 原始解码 RGB 的量化误差。

这不是风格转换或生成式超分；gamma/matrix 的其它取值仅在原生参考测试里验证。

### 3.3 纯数学验证

1. 仅内置 `PURE MATH TRIANGLE · 8×6` 满足 `pure_math_allowed`；其它资产启动前拒绝。
2. 模型阅读 NDC 顶点、视口、像素中心覆盖、无光照平色规则，返回 `screen_vertices` 与 48 个 RGB 像素。
3. `parse_pure_math_pixels()` 严格解析矩阵（支持整数三元组或 hex 行）。
4. **模型矩阵作为输出帧**写入缓存；C11 参考光栅作为参考帧；指标衡量模型数学推理，错误不会被替换。

## 4. v2 并发、暂停、取消与缓存一致性

- Engine 在独立线程运行 `asyncio.run()`，UI 线程只收信号；快照有锁保护。
- worker 数 `min(concurrency, task_count)`，每个任务一次模型工具请求；usage 逐请求累加，tokens/s 用 4 秒滑窗。
- 暂停置 Event 并记录暂停开始；在途请求/C 计算收尾后 worker 在领取下一帧前等待；不会启动新请求。
- 取消设置 cancel Event，线程安全地取消 asyncio 任务；TaskGroup/外层异常归一；未完成目录 `discard()`；最终状态 cancelled，不暴露半成品。
- 工具协议失败重试一次；网络/缓存/原生错误走明确异常路径，任务 failed 并清理。
- RAM 预算在 FrameStore 初始化即按两套帧预测，超过直接 `CacheCapacityError`，此时 0 AI 请求。DISK 开始前检查剩余空间并留余量。
- Disk 写入用同目录临时文件 + `os.replace`；finalize 读回所有输出与参考帧；manifest 原子写；`list_disk_caches` 只展示 complete。
- `get_frame/get_reference` 对磁盘 memmap 读取后显式复制为独立连续 uint8，避免文件句柄锁定与外部修改污染。

## 5. v3.0 原生架构

详细协议与验收在 `v3-native-c/README.md`，这里列不变量：

| 模块（位于 `v3-native-c/src/`） | 不变量 |
|---|---|
| `aether_protocol.h` | 小端打包 wire layout；命令/载荷大小固定或显式计数；与 sender/server 共用 |
| `aether_pipeline.c` | 状态机；长度/finite/索引/上限校验；只在 CMD_PRESENT 后由服务端收帧；未知命令拒绝 |
| `aether_gpu_core.c` | 自包含 C11 核心；GDI BGR 修正；版本 ABI |
| `aeth_cache.c` | 64 字节头 + offsets + raw RGB；保存校验；加载核对文件长度、每项偏移、payload；堆上限在添加/加载前强制 |
| `aeth_program.c` | 真实立方体网格与矩阵；生成 7 类命令×12 帧；PPM 读写用于测试 |
| `aeth_ai.c` | WinHTTP HTTPS；JSON 完整转义；工具信封严格数值校验；1–100 并发上限；线程结束再聚合；DPAPI 密文；key 短暂驻留并清零 |
| `win32_ui.c` | 真实按钮；同步本地渲染、后台 AI 线程回 PostMessage；GDI 显示；定时器只轮播缓存帧 |
| `overlay.c` | 手动拖拽+二次确认；工作区边界；指定扩展样式；最小化事件即时+30 ms 守卫；恢复不重授 |
| `pipe_server.c` | Named Pipe 字节流按 header/payload 精确读取；PRESENT 入堆缓存；断开后写 PPM/.aeth |
| `aether_hook_stub.c` | pid/token/映像名/同目录 allowlist；只改自己 IAT 槽；detach 恢复；无注入 API |
| `aether_3d_app.c` | 独立 sender；正常直写 pipe；`--hook-test` 验证原桩→拒绝→attach→实际转发→detach |

### 5.1 `.aeth` 布局

```text
offset 0     64-byte header:
             magic "AETH" | version u32 | header_bytes | width | height |
             fps_milli | frame_count | index_offset u64 | data_offset u64 |
             payload_bytes u64 | reserved
offset 64    (frame_count + 1) × u64 offsets: 0, F, 2F, ... frame_count*F
offset data  raw RGB24 frame 0 ... frame N-1, F = width*height*3
```

加载拒绝错误版本、截断、布局不一致、偏移不精确、空缓存、超堆配额；没有内核内存映射或持久化可执行内容。

### 5.2 原生并发

`aeth_ai_run_batch` 创建 `min(concurrency, requests)` 个 Win32 线程；共享只读配置/请求体与结果数组，按索引领取任务，每线程独立 WinHTTP 会话。`Interlocked` 维护 active/max_active；线程全部 join 后主线程聚合成功数/tokens。主程序验证 `requests 1..1000`、`concurrency 1..100`，越界 exit 2。真实公共网关实测 1 路探针和 5 路并发；没有声称 100 路真实压测。

## 6. 安全与信任边界

```text
可信 / 可审计代码 ─────────────────────────────────────────────
  本项目 Python/C 源码、C11 内核、独立参考、本地缓存格式校验
半可信外部输入 ───────────────────────────────────────────────
  LLM 返回文本、用户提供的 OBJ/JSON/AEGP、外部媒体、命名管道客户端
外部服务 ─────────────────────────────────────────────────────
  OpenAI 兼容网关（TLS）；只发送必要提示/元数据，不在仓库保存 key
明确不可信/禁止默认启用 ──────────────────────────────────────
  真实桌面抓屏（仅授权矩形、仅用户操作）、外部进程 hook、内核驱动蓝图
```

- 模型返回永远当不可信文本校验；不是可信代码执行。
- 缓存加载检查边界，不 pickle、不执行代码。
- Named Pipe 默认无认证，仅本机原型，不监听网络。
- IAT 原型仅用于自己 exe，不调用 `OpenProcess/WriteProcessMemory/SetWindowsHookEx/CreateRemoteThread`；不是恶意代码防护。
- DPAPI 密文/环境 key 不进日志；公开包不含任何运行时密钥或缓存。

## 7. 失败模式与用户可见行为

| 失败 | 行为 |
|---|---|
| API 网关不可用/超时/工具信封非法 | 临时错误重试；非法信封重试一次；失败任务明确 error、清理半成品、可重试；不会静默用默认值冒充 AI |
| 原生 DLL 缺失/缓冲非法 | `NativeGpuError`，不返回假帧 |
| RAM 配额不足/磁盘空间不足 | 启动前或写入时拒绝；0 AI 或任务失败并清理 |
| 用户暂停/取消 | 在途安全收尾或取消；无新请求；取消清目录 |
| 未授权/越界/任务栏矩形 | 不授权，提示；默认不接管 |
| 最小化 | 立即释放并隐藏，恢复不重授 |
| v3 堆配额/缓存损坏 | 添加返回负码或加载失败，不越界写 |
| v3 AI HTTP 400/401/403 | 记录状态与响应摘要，不盲目重试 |
| v3 桌面采集失败 | 仅授权按钮路径；用户态限制明确报错，不伪造图像 |

## 8. 扩展指南

- **新增确定性 3D 图元/指令**：先扩展 `gpu_ir` 或 v3 protocol，加独立参考计算、数值误差测试、协议负例，再更新 UI/提示。不要直接让模型生成像素替代内核。
- **新增媒体保真格式**：定义输入/输出量化模型与独立解码参考；同时报告内核一致性和对原始输入的量化误差。
- **性能优化**：可做磁盘缓存 RAM 预加载、按视图懒读参考帧、异步预取；不要通过跳帧/生成插帧掩盖低帧率。缓存格式或播放策略改动必须补回放/暂停/seek/循环测试。
- **驱动研究**：仅在隔离 VM、合法 WDK/签名路径进行；蓝图不是可直接安装产物，继续实现前先做威胁模型与回滚方案。

返回 [项目总览](../README.md) · 阅读 [验收证据](ACCEPTANCE.md) · 规划见 [ROADMAP](ROADMAP.md)。
