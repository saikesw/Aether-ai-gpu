# AETHER · 确定性 AI 虚拟显卡 v2.0

> v2.0 的像素不来自生成模型，也不经过任何艺术调色或风格滤镜。模型在工具模式只做**确定性的渲染指令解析与工具调用校验**；真正写像素的是本项目编译的 C11 原生 DLL。独立 NumPy 双精度参考实现逐帧重算并给出 PSNR、MAE、像素一致率。  
> 同级的纯 C11 工程 [aether-gpu-native-c](../v3-native-c/README.md) 是后续 v3.0；v2.0 不依赖它。

![v2 主界面：离线回放真实旋转立方体缓存](docs/screenshots/03-cube-tools-telemetry.png)

## 1. v2.0 实际交付内容

- **保留的 v1 底座**：深空玻璃 PySide6 UI、自绘图标/控件、FrameStore 原子写入、CachedPlayback 零 AI 回放、Windows DPAPI 设置保存、1–100 路异步 HTTP 客户端、任务暂停/取消/失败清理、授权覆盖层与最小化归还。
- **彻底移除的 v1 艺术层**：`aether/core/schema.py` 的 Look IR/风格表、`prompts.py` 的艺术导演提示词、`renderer.py` 的生成式海报/滤镜光栅器均已删除；应用代码中不存在可调用的艺术滤镜、艺术色板或风格选项。
- **新增原生核心**：`native_core/aether_gpu_core.c` → `aether_gpu_core.dll`，MSVC C11 `/O2 /LD`。导出 `aether_render_3d`、`aether_yuv444_to_rgb_tile`、`aether_gdi_present`、版本查询。
- **重构的三种运行模式**：3D Draw Call 工具解析、原画保真媒体 YUV 重建、AI 纯数学推理验证。工具解析与纯数学模式在左栏「算力分工」显式选择。
- **三视图遥测**：小屏区可切换「AI 输出 / 参考真值 / 左右对照」；右栏实时显示 PSNR、MAE、像素一致率，以及帧进度、AI 吞吐、缓存占用、时间、AI 指令解析记录。
- **真实缓存迁移**：开发机 `data/cache` 中原有四份 v1 艺术缓存已整体移出并清空，替换为本次真实 API 实测生成的 4 份 v2 确定性缓存（3D、图片、视频、纯数学验证）。**公开源码包出于隐私、体积与密钥卫生不携带 `data/` 运行时目录；缓存清单与数据见第 4 节，运行验收脚本可在本机重建。**

## 2. 编译、运行、测试命令

工作目录示例为 `C:\aether-ai-gpu\v2-python-studio`，PowerShell 中执行：

```powershell
cd C:\aether-ai-gpu\v2-python-studio

# 1) 编译 C11 原生 DLL（自动寻找本机 VS2019 vcvars64.bat；路径不同可先手工 call vcvars64）
cmd /c "cd /d C:\aether-ai-gpu\v2-python-studio\native_core && build.bat"

# 2) 前台运行可视化应用（更推荐看日志）
.\.venv\Scripts\python.exe main.py
# 或 run.bat：已有 .venv 时用 pythonw 后台启动

# 3) 全部自动化测试（40 项）
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# 4) 真实 API 验收（读取已配置 .env；产生 4 份 data/cache 新缓存和 docs/acceptance/v2_acceptance.json）
.\.venv\Scripts\python.exe tools\v2_acceptance.py

# 5) 仅截取本应用自己的窗口更新 docs/screenshots（从不全屏抓桌面）
.\.venv\Scripts\python.exe tools\capture_v2_screens.py

# 6) 重新导出外部 OBJ / GPU JSON / AEGP 二进制示例指令流
.\.venv\Scripts\python.exe tools\export_sample_streams.py
```

编译器实测为 fetch 的 MSVC 2019 `cl.exe 19.29`、Windows SDK 10.0.19041，`/std:c11 /O2 /W3`。环境变量 `AETHER_API_KEY`、`AETHER_MODEL`、`AETHER_MAX_RENDER_SIDE` 可覆盖保存设置；`.env` 不入库、不写入缓存或日志。`data/settings.json` 的密钥经 DPAPI 加密。

## 3. 架构与真实计算路径

### 3.1 C11 原生核心

| 导出 | 实际算法 | 输入/输出 |
|---|---|---|
| `aether_render_3d` | 列主序 MVP → 齐次除法 → 屏幕空间 edge-function 重心光栅 → z-buffer → 逐片段法线/世界位置插值 → 环境+发射+多方向 Lambert 漫反射+Blinn-Phong 高光 → 可选 sRGB OETF → 量化 | 位置/法线 float32、int32 三角形索引、MVP/Model、相机、至多光源、材质、clear color → RGB24 uint8 |
| `aether_yuv444_to_rgb_tile` | 每平面独立中心映射双线性、BT.709 limited/full 系数、可选 gamma、clamp/量化；支持 ROI 分块写入完整目的帧 | YUV444p 三平面 uint8 → RGB24 uint8 |
| `aether_gdi_present` | `SetDIBitsToDevice`（等尺寸）或 `StretchDIBits`（缩放）。24-bpp `BI_RGB` 扫描行要求 BGR，因此内部显式做 RGB24→BGR24 后送显 | 任意真实 Win32 HWND（本应用自己的窗口或隐藏测试窗口）+ RGB 帧 |

`aether/core/native_gpu.py` 是 ctypes ABI 包装，先检查顶点/法线/索引矩阵范围，再调用 DLL。错误码返回明确异常，不做假数据回退。

GDI 的通道顺序由真实窗口截图发现并修复：早期只验证返回行数为 240，截图却出现橙蓝互换。v2 DLL 与 v3 独立核心都改为在送显前转 BGR；原生 Win32 窗口自身 `PrintWindow` 截图现在背景为正确深色、立方体为正确暖色。`tests/test_schema_renderer.py` 在隐藏真实 STATIC 窗口上验证 GDI 返回行数，v3 UI 截图进一步验证色彩。

### 3.2 确定性指令流与独立参考

- `aether/core/gpu_ir.py`：真实内置立方体（24 顶点/12 三角形/3 光源）、分面八面体（24 分面顶点/8 三角形）、纯数学 8×6 单三角形；支持 `.obj`（面三角化、法线读取或顶点平滑法线计算、居中规范化）、GPU JSON Draw Call 序列、以及真实的 `AEGP v1` 二进制格式（自描述头、每帧 mesh/MVP/model/material/lights）。外部示例在 `assets/sample_3d/`。
- `aether/core/reference.py`：**独立于 C 的 NumPy float64 实现**。逐三角形向量化光栅，深度更新、法线插值、光照公式、YUV 解码均为另一套代码；不调用 DLL，也不把 C 输出当参考。
- `aether/core/pixel_ops.py`：把原始 RGB24 编码成 BT.709 limited 8-bit YUV444p 平面，仅作颜色空间可逆表示，绝无风格化。
- `aether/core/engine.py`：每帧一个异步 worker。先请求真实模型，校验工具信封，再在线程池调用 C 内核和独立参考；`FrameStore` 原子写输出帧和参考帧，校验封存后才发射 `completed`。暂停会等在途请求收尾后不再发起新请求；取消取消 asyncio 任务并删除半成品目录。
- `FrameStore`：RAM 预测配额按输出+参考两套帧计算，避免超配；DISK 每帧 `frame_XXXX.npy` 与 `reference_XXXX.npy`，manifest 保存 recipe、工具 trace、逐帧和聚合误差。硬盘读取返回独立可写副本，不锁文件。

### 3.3 三种模式

1. **AI 指令解析 + C11 内核执行（`tool`，默认）**
   - 3D：把权威渲染指令包（宽高、gamma/cull、顶点/三角形/光源数、材质、光源、MVP/Model、view_pos）发给模型；模型必须返回 `aether.render.draw_frame`，并给出与指令一致的计数、`blinn_phong` 等。C11 DLL 真正执行这些顶点/矩阵/光照。模型不能改像素，不输出颜色纹理。
   - 媒体：解码后的每一帧先量化为 BT.709 limited YUV444p；模型只返回 `aether.render.yuv444_frame` 校验信封（YUV444P、BT.709、limited、尺寸、gamma=1）。C11 内核从平面重建 RGB，不添滤镜/水印/重绘。
2. **AI 纯数学推理 · 低分辨率验证（`pure_math`）**
   - 只允许内置 8×6、48 像素、无光照、平面单三角形。AI 直接阅读 NDC 顶点与规则，自行输出 `screen_vertices` 和完整 RGB 像素矩阵；**AI 的矩阵就是被缓存并评分的输出帧**，C11 参考光栅结果只作真值对照。其它分辨率/媒体/任意场景会被拒绝，不冒充通用纯数学模式。
3. **参考真值（显示/校验层）**：不是第四条 AI 管线。每帧由独立 NumPy 参考计算，可写入缓存并离线查看、左右对照。

## 4. 真实 API 验收数据（2026-12-25）

网关 `https://tokenrhythm.studio/v1`，模型 `deepseek-v4.1-flash-1214`；工具调用 temperature=0、推理强度 low、`response_format=json_object`；纯数学 high。以下全部由实际 `RenderEngine.start()` 发出真实网络请求并封存得到，不是模拟值。原始证据：[docs/acceptance/v2_acceptance.json](docs/acceptance/v2_acceptance.json)，逐帧 metrics 与工具解析 note 在 manifest/JSON 中。

| 实际任务 | 模式/输出 | 帧数·分辨率 | 墙钟耗时 | 真实请求 | prompt / completion / total tokens | 费用约 CNY | 缓存输出+参考合计字节 |
|---|---|---:|---:|---:|---:|---:|---:|
| `v2-3d-cube` 旋转立方体 | tool / 3D | 12 · 320×240 | 6.770 s | 12 | 10,295 / 2,801 / 13,096 | 0.020746 | 5,532,672 |
| `v2-fidelity-image` lakeshore 静图 | tool / 原画媒体 | 1 · 960×590 | 2.201 s | 1 | 505 / 102 / 607 | 0.000537 | 3,398,656 |
| `v2-fidelity-video` lakeshore 16 帧 | tool / 原画媒体 | 16 · 960×590 | 20.633 s | 16 | 7,881 / 2,702 / 10,583 | 0.018689 | 54,378,496 |
| `v2-pure-math` AI 纯数学三角 | pure_math / AI 直接像素 | 1 · 8×6 | 9.548 s | 1 | 545 / 2,075 / 2,620 | 0.008845 | 544 |
| **合计** | | **30 帧** | | **30** | **19,226 / 7,680 / 26,906** | **0.048817** | **63,310,368 B ≈ 60.38 MiB** |

并发设置 5 时三个多帧/工具任务实际 `workers_executed=5`、`worker_limit=5`，API usage.requests 等于帧数（v2 无额外艺术导演主调用）。全部任务 `completed`，封存后 `FrameStore.finalize()` 读回输出与参考校验通过。上表费用是网关返回 usage 的估算，不是账单。

### 4.1 C11 输出 vs 独立 NumPy float64 参考真值

| 任务 | PSNR（MSE=0 记为 ∞） | MAE | 像素一致率（RGB 三元组完全相同） | 通道一致率 | 最大通道差 |
|---|---:|---:|---:|---:|---:|
| 旋转立方体 12 帧 | ∞（全部 12 帧 MSE=0） | 0.0 | 100.0% | 100.0% | 0 |
| 原画保真图片 1 帧 | ∞ | 0.0 | 100.0% | 100.0% | 0 |
| 原画保真视频 16 帧 | ∞（全部 16 帧 MSE=0） | 0.0 | 100.0% | 100.0% | 0 |
| AI 纯数学推理 vs C11 参考 | ∞（48 像素全部相等） | 0.0 | 100.0% | 100.0% | 0 |

AI 成本高低不等于像素来自艺术模型：工具模式中模型只返回计数/模式校验 JSON，C11 精确计算；实际原始响应密文费用证据来自 usage 与缓存 tool trace。

### 4.2 原画媒体保真要诚实区分两组误差

上表是 **C11 解码输出 vs 独立解码器对同一 YUV444p 平面** 的一致性，二者逐字节相同只能证明内核实现与数学规格一致，**不表示量化回 RGB 与原始解码 RGB 比特无损**。RGB→8-bit YUV444p→RGB 会量化。对原始 OpenCV/Pillow 解码的 960×590 RGB 实测：

| 媒体 | PSNR（对原 RGB） | MAE | 像素完全一致率 | 通道一致率 | 最大通道差 | 最小逐帧 PSNR |
|---|---:|---:|---:|---:|---:|---:|
| lakeshore_dusk.jpg（1 帧） | 52.038845 dB | 0.400975 | 16.0403% | 60.1851% | 2 | 52.038845 dB |
| lakeshore_breathing.mp4（16 帧，原解码后取 960×590） | 52.004172 dB | 0.404535 | 15.1804% | 59.8141% | 2 | 51.931101 dB |

因此准确说法是「原画构图/颜色保真，PSNR≈52 dB、最大量化误差 2、无可感知风格改变」，而不是「逐字节无损」。量化误差来自 8-bit YUV 中间表示；YUV444 不含色度下采样，没有 4:2:0 色边损失。gamma=1 是原画还原要求；内核支持 gamma/matrix 对照仅在自动化参考测试中验证，产品媒体路径固定 identity/limited。

### 4.3 指标定义与聚合

- `MSE = mean((output-reference)^2)` 对全部 H×W×3 uint8 通道；`PSNR = 10·log10(255²/MSE)` dB，MSE=0 时存储 `psnr_db=None`、UI 显示 `∞`，绝不伪造一个大有限数。
- `MAE = mean(|output-reference|)` 对全部通道，单位 0–255 灰阶码值。
- `pixel_match_percent`：一个像素 R、G、B 三个通道都相等的像素占比（UI「像素一致率」）；另存 `channel_match_percent` 供分析。
- `max_abs_diff`、逐帧 `mse`、`pixels` 也保存在 manifest/JSON。多帧聚合 PSNR 用总平均 MSE 折算，等于帧数加权功率；不是简单 dB 算术平均。`min_psnr_db` 是逐帧最小。 
- `tests/test_schema_renderer.py` 用已知单像素差值手算校验这些公式；分面八面体测试为真实近似对比：C float32 与独立 float64 在一个像素有 1 LSB 差异，PSNR≈101.76 dB、MAE≈4.34×10⁻⁶、像素一致率 99.9987%，并非宣称所有场景永远比特相等。

### 4.4 开发机实测生成的缓存（运行时数据不随仓库分发）

| 目录 | 标题 | 类型/模式 | 帧 | 缓存字节（含参考） |
|---|---|---|---:|---:|
| `20261225-220332-d18a` | ROTATING CUBE · 确定性 3D 指令流 | draw / tool | 12 | 5,532,672 |
| `20261225-220339-00d8` | lakeshore_dusk.jpg | image / tool | 1 | 3,398,656 |
| `20261225-220342-5771` | lakeshore_breathing.mp4 | video / tool | 16 | 54,378,496 |
| `20261225-220404-7dc2` | PURE MATH TRIANGLE · 8×6 | draw / pure_math | 1 | 544 |

旧 v1 四份艺术缓存先在开发机归档到项目外（28,807,209 B），随后从 `data/cache` 全部删除；应用代码不能生成或回放它们，GUI 只识别新 manifest 的 `metadata` 确定性工具记录。归档不属于运行交付。公开仓库不包含任何真实缓存文件、用户后来生成的其他视频缓存、日志或 DPAPI 设置；下表是开发机验收时的只读记录，也是截图与验收 JSON 的来源。

## 5. 自动化验证

`python -m unittest discover -s tests -v`：**Ran 40 tests … OK**。v1 的艺术语义测试全部改造，当前覆盖：

- `test_schema_renderer.py`：原生版本 ABI；内置真实网格/JSON 工具信封/尺寸非法拒绝；纯数学矩阵解析；C vs NumPy 立方体逐字节、八面体近似、纯数学 8×6 行列真值；畸形索引/缓冲异常；YUV BT.709 full/limited/gamma/缩放/分块等价、随机输入；原始静图量化误差；PSNR/MAE/一致率手算公式；真实隐藏 Win32 HWND GDI 返回 240 行；AEGP 编解码与截断拒绝；GPU JSON 校验；OBJ 三角化/法线/实际光栅。
- `test_cache.py`：RAM 配额/只读、Disk 原子封存/重开/副本/删除、参考帧成对持久化与双倍预算、缺参考未完成拒绝、损坏/不完整不可见。
- `test_engine_fake.py`：协议忠实异步假模型（非真实验收数据）验证真实 C DLL/参考并行、8 帧媒体工具任务、4 帧立方体工具任务、并发上限、暂停在途收尾、取消删半成品、失败报错清理、RAM 无磁盘文件、预留配额失败前 0 AI 请求、纯数学模式把 AI 像素作为输出评分且非法资产被拒绝。
- `test_media_playback.py`：真实样本图片/视频加载、最大边长护栏、均匀采样保持时长、外置/内置指令流资产、CachedPlayback 播放/暂停/seek/step/loop/finish。
- `test_overlay_safety.py`：默认不接管；手动拖拽后第二次确认精确矩形；Esc 取消不授权；越界/任务栏拒绝；最小化立即归还、恢复不重授；未授权帧不送显。
- `test_deterministic_modes.py`：合成授权区域采集→YUV→C 分块解码回填→独立参考一致；UI 离屏实例化、三种视图、指标瓦片实际显示、无艺术策略控件。

真实 API 验收单独执行，不能由假模型测试替代；上面第 4 节才是验收证据。

## 6. UI 与安全覆盖层

v2 应用内自产截图（仅 `win.grab()`/`dialog.grab()`，没有全屏桌面抓取；真实 Windows 平台渲染中文字体）：

- [01-console-idle.png](docs/screenshots/01-console-idle.png)：空状态、算力分工、零滤镜说明。
- [02-source-cube-preview.png](docs/screenshots/02-source-cube-preview.png)：必载入旋转立方体的真实 C11 指令预览。
- [03-cube-tools-telemetry.png](docs/screenshots/03-cube-tools-telemetry.png)：真实封存立方体离线回放，右栏 PSNR∞/MAE0/一致率100%、12帧、耗时、缓存、AI工具解析。
- [04-pure-math-split.png](docs/screenshots/04-pure-math-split.png)：真实 AI 纯数学缓存左右对照；左为模型自己推理的 8×6 输出，右为 C11 参考；最近邻放大保留像素块。
- [05-lakeshore-fidelity-split.png](docs/screenshots/05-lakeshore-fidelity-split.png)：真实静图保真缓存左右对照。
- [06-program-dialog.png](docs/screenshots/06-program-dialog.png)：内置立方体/八面体/纯数学，外部 OBJ/GPU JSON/AEGP 二进制指令流选择。
- [07-gateway-settings.png](docs/screenshots/07-gateway-settings.png)：网关/模型/并发/最大视频帧数/RAM 配额/超时/媒体最大边长护栏；密钥始终 password 掩码+DPAPI。
- [08-cache-library.png](docs/screenshots/08-cache-library.png)：四份新缓存、模式标签、逐份 PSNR/MAE/一致率、token/费用/耗时与删除/回放入口。

覆盖层红线保持：默认真实桌面完全不被本应用接管；主窗是小屏应用内预览；只有用户手动拖拽、再次确认合法矩形（排除任务栏）后才显示顶置、鼠标穿透、不可激活的工具窗口送显缓存帧。60 ms `IsIconic` 守卫和 `changeEvent(WindowStateChange)` 即时归还；恢复不自动重授；ESC 紧急停止取消 AI/暂停回放/撤权。

**授权区确定性回填**：授权生效后安全栏按钮「采集授权区并回填」才启用。它只对已授权矩形调用 `QScreen.grabWindow(0,x,y,w,h)` 读真实桌面 RGB，随后 BT.709 limited YUV444p 编码、C11 `aether_yuv444_to_rgb_tile` 按 96 行分块解码回填覆盖层，并报告 C 内核 vs 独立参考 MAE。不是驱动、不是注入、不做风格处理。「采集授权区并回填」在自动验收中没有对用户真实桌面调用：隐私边界，仅用合成图像注入 `grab` 的单元测试验证像素往返/分块/回填指标；授权选区/最小化本身由真实 Qt 覆盖安全测试验证。用户态抓屏可能受独占全屏、受保护叠加层/硬件平面或 DPI 影响，失败会明确提示而不伪造结果。 

## 7. 限制与不夸口

- 默认工具模式 AI 是**指令解析器**，不自行算 3D 图元，所以不会产生艺术风格，但依赖网关工具 JSON 稳定；字段/工具名不符会重试一次再失败，不静默用默认值冒充 AI 结果。
- AI 纯数学只对 8×6 三角形开放，是真实的模型输出评分能力验证，不是通用任意分辨率生成器；换更大分辨率或媒体会被拒绝。
- C 核心是 CPU 软件光栅器：一个 Draw Call 一个深度/颜色缓冲，Python v2 每帧一个 draw；无纹理/透明/抗锯齿/近裁剪面裁剪/复杂 PBR。任一顶点 `w` 过小或在其后被跳过，复杂场景需上层裁剪；超 4096² 或原生计数护栏拒绝。它不直接与硬件 GPU 驱动竞争性能。
- 「参考真值」是本项目独立 float64 NumPy 数学规格实现，不是 NIST/第三方认证 oracle；它对同一公开指令公式求解，用于捕获 C 实现偏差和量化差异，不能证明规格本身适用于所有渲染需求。
- GDI 送显是真实 Win32 软件 API，但 v2 Qt 主界面小屏/覆盖层仍是 QPainter 光栅绘制（软件）；v2 DLL 的 `aether_gdi_present` 通过隐藏真实窗口单测与 v3 原生 UI 实际截图验证，并未把 v2 整个 UI 改写为 GDI。商品级显示驱动/系统级接管不在 v2，见 v3 蓝图的安全边界。
- v1 艺术缓存不再兼容；旧归档含旧艺术数据，只作迁移追溯，应用永不加载它。新缓存显著更大，因为每帧同时持久化输出和参考真值；RAM 配额、磁盘可用空间会提前检查。
- 真实 API 结果与费用随网关/模型版本变化；上表是一次可追溯实测，不保证每次网络时延或成本完全相同。 

## 8. v3.0 位置

纯 C11 工程位于 [../aether-gpu-native-c](../v3-native-c/README.md)：独立的 `aether_c_gpu.exe`、`aether_3d_app.exe`、受限 `aether_hook_stub.dll`、`.aeth` 缓存、WinHTTP/DPAPI、Win32 UI/覆盖层以及仅文档源码的 IddCx 蓝图。其真实编译运行结果独立记录在 v3 的 README，不混入上表 v2 数据。
