# Changelog

本项目采用人类可读版本记录；日期为 Asia/Shanghai。没有声称符合某个未实际执行的自动化发布流程。

## [Unreleased]

### Planned

- 硬盘缓存播放预加载到 RAM、按视图懒加载参考帧、帧间隔基准。
- 帧率/时长 UI 更透明、可选播放速度；不生成插帧。
- 协议 fuzzing、更多几何/媒体参考与 CI 打包。

详见 [docs/ROADMAP.md](docs/ROADMAP.md)。

## [v3.0.0] — 2026-12-25 / 开源整理 2026-12-26

### Added

- 独立纯 C11 工程 `v3-native-c/`，不依赖 Python/OpenCV/NumPy/PySide6，不加载 v2 DLL。
- `aether_c_gpu.exe`：打包二进制协议、真实 C11 3D 光栅与 BT.709 YUV444→RGB、PSNR/MAE/像素与通道一致率。
- 堆配额与 `.aeth` 连续帧缓存：校验头/偏移/长度/配额，保存重开逐帧相等。
- WinHTTP 原生客户端、JSON 安全转义、工具信封数值校验、1–100 并发参数、Win32 线程与 Interlocked 统计、DPAPI `CryptProtectData/CryptUnprotectData`。
- 原生 Win32 UI：真实渲染、AI verify 后台线程、保存 `.aeth`、GDI 送显；自有窗口 `PrintWindow` 截图验证真实颜色。
- 原生手动选区窗口、二次点击/Enter 确认、顶置鼠标穿透工具覆盖层、`WM_SIZE` 即时归还 + 30 ms `IsIconic` 守卫、恢复不重授。
- Named Pipe 服务端与独立 `aether_3d_app.exe` sender；84包/13,296B/12帧端到端同哈希。
- `aether_hook_stub.dll`：仅同目录目标进程的受控 IAT 拦截原型，attach/detach、负例拒绝；不全局注入。
- `driver_iddcx_blueprint/`：仅未编译、未安装的 IddCx 研究源码/文档与 ring 协议提案。
- MSVC `build.bat` 与 CMakeLists 双构建；CMake Release 产物独立 selftest PASS。
- 修复 GDI `BI_RGB` 24-bpp BGR 顺序：两代核心先显式 RGB→BGR，真实窗口截图背景/立方体颜色正确。

### Verified

- 原生光栅/YUV selftest 对独立参考 PSNR ∞、MAE0、像素一致率100%、最大差0。
- 清除环境变量 key 后真实 DPAPI + WinHTTP `requests5/concurrency5`：5/5成功，最高 active5，1,963 tokens，1.948746 s；原生 UI 按钮路径另行实测成功。
- 原生覆盖层真实最小化归还本次测得10.058 ms，恢复保持撤销。

## [v2.0.0] — 2026-12-25 / 开源整理 2026-12-26

### Changed — 返工而非叠功能

- 彻底移除 v1 艺术滤镜、艺术导演提示词、Look IR/风格表、生成式海报渲染器与 UI 风格选项；删除旧模块而非隐藏开关。
- 重构为三种确定性职责：工具指令解析、原画保真媒体、AI 纯数学验证。
- 原生核心升级为真实 C11 3D 光栅、BT.709 YUV444→RGB tile、GDI 软件送显；保留并复用 v1 可靠 UI/缓存/回放/并发/安全底座。
- 缓存升级为输出帧+独立参考帧成对持久化，RAM 预算双倍预测，manifest 记录逐帧/聚合误差与工具 trace。

### Added

- `aether/core/gpu_ir.py`：内置立方体/八面体/纯数学三角、OBJ/GPU JSON/AEGP v1 二进制指令流。
- `aether/core/reference.py`：独立 float64 NumPy 光栅/YUV 解码与 PSNR/MAE/像素/通道一致率；MSE=0 用 ∞/None。
- 三视图小屏：AI 输出 / 参考真值 / 左右对照；右栏实时误差遥测与 AI 指令解析记录。
- 真实缓存库展示每份模式、帧数、PSNR/MAE/一致率、耗时、tokens/费用。
- 授权区用户态抓取→YUV444→C11 分块确定性回填→独立参考误差，仅在授权生效后启用。
- 40 项自动化测试（v1 艺术语义测试全部改造）；真实 API 四任务/30帧验收与8张自产截图。
- 修复 GDI RGB/BGR 顺序；实际原生截图验证颜色。

### Verified

- C11 vs 独立参考：真实立方体12帧、图片1帧、视频16帧全部 PSNR ∞/MAE0/像素一致率100%。
- 真实 AI 纯数学输出48像素与 C11 参考100%一致。
- 对原始 RGB 量化：静图 PSNR52.038845 dB/MAE0.400975/最大差2；视频 PSNR52.004172 dB/MAE0.404535/最大差2。
- 30真实请求、26,906 tokens、估算¥0.048817；全部任务 completed 并读回校验。

### Removed

- v1 艺术风格/色板/海报滤镜、生成式矢量场景、`renderer.py` 等；旧四份艺术缓存从活动 data/cache 清除，备份不进入公开仓库。

## [v1.0.0] — 内部前身，不随公开包分发

- 首次证明 AI 可驱动本地渲染、PySide6 深空玻璃 UI、缓存/回放/并发/授权底座。
- 包含后来被彻底拆除的艺术方向/风格/滤镜层；其源码、截图、缓存与备份均不作为当前开源交付。

[Unreleased]: #unreleased
[v3.0.0]: #v300--2026-12-25--开源整理-2026-12-26
[v2.0.0]: #v200--2026-12-25--开源整理-2026-12-26
