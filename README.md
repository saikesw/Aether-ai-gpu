## 真诚感谢LINUX.DO论坛的诸位佬友
## https://linux.do
# AETHER · AI 虚拟显卡

### 让 AI 负责理解意图，让数学负责落笔。

> **AETHER 不是又一个“让模型画图”的项目。**  
> 它把生成式 AI 从画师的位置上请下来，放到**指令编译器 / GPU 调度器**的位置；把真正决定每一个像素的坐标、深度、法线、光照、色域转换和一致性校验，交还给可审计、可复现的确定性内核。

<p>
  <img alt="v2.0 deterministic studio" src="v2-python-studio/docs/screenshots/03-cube-tools-telemetry.png" width="100%">
</p>

<p align="center">
  <b>Python / PySide6 Studio · C11 Software GPU · WinHTTP Native Client · DPAPI · Win32 / GDI · Named Pipe · IddCx Blueprint</b><br>
  <code>v2.0.0</code> 完整桌面应用 ＋ <code>v3.0.0</code> 独立纯 C11 工程 · MIT License · Windows x64
</p>

---

## 1. 这套项目到底“传奇”在哪？

大多数 AI 图像项目的技术路线是：**给模型更多参数，让它画出更漂亮的像素**。AETHER 反过来问了三个问题：

1. **如果 AI 不画像素，它还能叫虚拟显卡吗？**  
   能。真实 GPU 里也不是每个单元都在“创作”：指令处理器解析命令，固定功能单元执行确定数学。AETHER 让模型只解析权威的 Draw Call / 像素格式指令包并返回严格工具信封，C11 原生内核执行 MVP、光栅化、z-buffer、Blinn-Phong 光照与 BT.709 YUV→RGB。
2. **如果 AI 输出错了，我们怎么知道？**  
   每一帧旁边都站着一个“证人”：一套与 C 核心完全独立的 NumPy float64 参考实现。它不调用 DLL，逐帧重算，然后给出 PSNR、MAE、像素一致率、通道一致率、最大误差。**没有参考真值的“AI 渲染”只是自说自话；可被证伪的渲染才是工程。**
3. **如果昂贵的推理已经完成，为什么每次播放还要再问一次 AI？**  
   不需要。AETHER 把慢的、概率性的“编译阶段”与快的、确定性的“运行阶段”分开。输出帧与独立参考真值一起原子写入缓存；回放阶段 **0 次 AI 请求、0 次实时光栅化**。缓存不是临时加速文件，而是**一次已完成推理的冻结产物**。

这三问，分别长成了 AETHER 的**算力分工、独立校验、确定性缓存**。再往前走一步：为了证明这套思想不依赖 Python 生态，v3 用纯 C11 重新实现了协议、渲染、校验、缓存、并发网络、Win32 UI 与安全覆盖层。  
**从“AI 画得好不好看”到“AI 的职责是否被正确安放、结果是否可验证”，这就是 AETHER 值得被记住的地方。**

完整思想史与方法论见 **[docs/VISION.md](docs/VISION.md)** —— 这不是普通的功能说明，而是这个项目真正的灵魂文档。

---

## 2. 一张图看懂：AI 到底碰了什么？

```text
                         ┌──────────────────────────────┐
   权威渲染指令包 ──────▶ │  LLM：只做解析 / 校验 / 工具 │
   (MVP、顶点、光源、     │  返回严格 JSON 信封           │
    材质、YUV 参数)       └──────────────┬───────────────┘
                                          │ 校验通过才执行
                                          ▼
   ┌────────────────────────────────────────────────────────────┐
   │ C11 原生确定性内核 aether_gpu_core.dll                     │
   │  · 3D：edge-function 光栅 → z-buffer → 插值光照 → sRGB     │
   │  · 媒体：BT.709 limited YUV444p → RGB24 → 可选 gamma        │
   │  · 送显：GDI SetDIBitsToDevice / StretchDIBits             │
   └──────────────────────┬─────────────────────┬───────────────┘
                          │ RGB24               │ 同一指令、另一套代码
                          ▼                     ▼
                  AI 虚拟显卡输出      独立 NumPy float64 参考真值
                          └──────────┬──────────┘
                                     ▼
                   PSNR / MAE / 像素一致率 / 最大通道差
                                     │
                                     ▼
                     原子 FrameStore（输出帧 + 参考帧）
                                     │
                                     ▼
                     CachedPlayback：零 AI、零重算、离线回放
```

**在工具模式里，AI 的输出是控制指令的校验信封，不是画面。画面由数学决定。**  
唯一让 AI 直接产出像素的是受严格限制的「纯数学验证沙盒」：只有 8×6、48 像素、无光照的单三角形。模型自己推理像素矩阵，C11 给出正确答案并评分；它可以对，也可以错，错了指标会如实下降。这种**把前沿模型放进可证伪的小实验里**，本身就是 AETHER 思路的一部分。

---

## 3. 实测，而不是形容词

所有数字来自真实 API、真实原生二进制运行，完整证据与复现方法见 **[docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)**。

### v2.0 · 真实 API 验收（2026-12-25）

网关 `tokenrhythm.studio/v1`，模型 `deepseek-v4.1-flash-1214`。

| 任务 | 帧数 · 分辨率 | 墙钟耗时 | 真实请求 / tokens | 估算费用 CNY | C11 输出 vs 独立参考 |
|---|---|---:|---:|---:|---|
| 旋转立方体 12 帧 | 12 · 320×240 | 6.770 s | 12 / 13,096 | 0.020746 | PSNR ∞，MAE 0，像素一致率 100% |
| lakeshore 静图 | 1 · 960×590 | 2.201 s | 1 / 607 | 0.000537 | PSNR ∞，MAE 0，像素一致率 100% |
| lakeshore 视频 | 16 · 960×590 | 20.633 s | 16 / 10,583 | 0.018689 | PSNR ∞，MAE 0，像素一致率 100% |
| **AI 纯数学推理** | 1 · 8×6 | 9.548 s | 1 / 2,620 | 0.008845 | **AI 直接输出的 48 像素与 C11 参考完全一致** |

**媒体保真不玩文字游戏**：C11 解码器与独立 NumPy 解码器对同一 YUV444p 平面逐字节相同；但对“原始解码 RGB”的 8-bit 颜色空间往返仍有量化误差：

| 媒体 | 对原始 RGB 的 PSNR | MAE | 像素完全一致率 | 最大通道差 |
|---|---:|---:|---:|---:|
| lakeshore 静图 | 52.038845 dB | 0.400975 | 16.0403% | 2 |
| lakeshore 视频 16 帧 | 52.004172 dB | 0.404535 | 15.1804% | 2 |

所以准确说法是 **“高保真量化往返、无可感知风格改变”**，不是“无损 RGB”。敢于把这两组容易混淆的指标分开报告，是 AETHER 的工程性格。

### v3.0 · 独立纯 C11 原生工程

| 验收 | 最终实测 |
|---|---|
| C11 光栅 vs NumPy float64 参考 | PSNR ∞，MAE 0，像素一致率 100%，最大差 0 |
| C11 BT.709 YUV444 探针 vs 独立参考 | PSNR ∞，MAE 0，像素一致率 100% |
| 12 帧二进制流 | 84 packets / 13,296 B / 12 DRAW_INDEXED / 12 PRESENT；两次 FNV1a64 均为 `6347b6f6b56d965b` |
| `.aeth` 堆缓存 | 12 帧 payload 2,764,800 B；重开逐帧 `memcmp` 相等；64 KB 配额拒绝 230,400 B 单帧且堆使用保持 0 |
| **真实 WinHTTP + DPAPI** | 清除环境变量 key 后 `--requests 5 --concurrency 5`：**5/5 成功，最高同时 active=5，全部一次 HTTP 200**，总耗时 1.948746 s，1,963 tokens |
| 原生 Win32 UI 的 AI 按钮路径 | 实际后台请求成功，状态栏显示 HTTP 200、约 1.5 s、tokens 与完整解析结果 |
| 独立 `aether_3d_app.exe` → Named Pipe | 84 包完整送达，服务端得到 12 帧、相同最后帧哈希 |
| 仅本项目 IAT 拦截原型 | 同目录 `aether_3d_app.exe` attach 成功并实际转发 13,296 B；错 pid/token、Python 进程均被拒绝；detach 恢复 |
| 原生手动授权 + 最小化归还 | 第一次拖拽仅预览，第二次确认才授权；真实 `ShowWindow(SW_MINIMIZE)` 后覆盖层撤销隐藏，本次实测 **10.058 ms**；恢复不重授 |

<p>
  <img alt="pure math AI pixels vs reference" src="v2-python-studio/docs/screenshots/04-pure-math-split.png" width="49%">
  <img alt="native C11 Win32 UI with real AI status" src="v3-native-c/acceptance/native_ui_ai.png" width="49%">
</p>

左：真实 AI 自己推理的纯数学像素与 C11 参考左右对照。右：纯 C11/Win32 原生窗口，状态栏为真实 WinHTTP 请求返回后更新的 token 与解析结果。

---

## 4. 两个版本，不是重复，而是思想的两次证明

### v2.0 · `v2-python-studio/` — 完整、可用、可离线回放的桌面产品

- 深空玻璃 PySide6 自绘 UI、三视图小屏、实时遥测、缓存库、设置对话框。
- 保留并加固：FrameStore 原子缓存、CachedPlayback、DPAPI、1–100 路异步并发、暂停/取消清理、手动授权覆盖层、最小化归还。
- C11 DLL：真实 3D 光栅、BT.709 YUV444 转 RGB、GDI 软件送显。
- 三种算力分工：工具指令解析、原画保真媒体、AI 纯数学验证。
- 40 项自动化测试通过；真实 API 实测 30 帧；8 张应用自产截图。
- 附加：授权矩形用户态抓取 → C11 YUV 分块确定性回填，带独立参考校验。

### v3.0 · `v3-native-c/` — 自包含的纯 C11 原生证明

- **无 Python / OpenCV / NumPy / PySide6 运行时依赖**，不加载 v2 DLL。
- `aether_c_gpu.exe`：二进制协议、C11 核心、`.aeth` 堆缓存、WinHTTP 原生线程并发、DPAPI、Win32 UI、GDI、授权覆盖层、最小化守卫、Named Pipe 服务端。
- `aether_3d_app.exe`：独立发送真实二进制 Draw Call 流的 3D 应用。
- `aether_hook_stub.dll`：只允许同目录本工程目标自己调用的 IAT 拦截原型；不全局注入。
- `driver_iddcx_blueprint/`：只读蓝图，未编译、未安装；本机没有驱动、没有测试签名、没有注册表改动。

详细导航：

- **[v2-python-studio/README.md](v2-python-studio/README.md)**：v2 架构、算法、40 项测试、逐项真实数据、UI 操作与边界。
- **[v3-native-c/README.md](v3-native-c/README.md)**：纯 C11 源码、命令格式、WinHTTP/DPAPI、验收日志、IAT 原型与驱动安全红线。

---

## 5. 仓库地图

```text
aether-ai-gpu/
├── README.md                    ← 你正在读的总览：思想、证据、入口
├── LICENSE                      ← MIT
├── CHANGELOG.md                 ← 版本演进与开源整理记录
├── CONTRIBUTING.md              ← 贡献指南：先对齐“可验证”价值观
├── SECURITY.md                  ← 威胁模型、密钥卫生、驱动/IAT 边界
├── docs/
│   ├── VISION.md                ← ★ 传奇思路全文：逆向设计、五条第一性原理、方法论
│   ├── ARCHITECTURE.md          ← 两版本架构、数据流、不变量、失败模式
│   ├── ACCEPTANCE.md            ← 真实验收证据索引与指标解释
│   ├── ROADMAP.md               ← 已实现 / 计划 / 研究 / 永不做
│   ├── FAQ.md                   ← 使用、性能、帧率、模型、安全常见问题
│   └── PUBLISHING.md            ← GitHub 上传前检查清单与仓库简介文案
├── v2-python-studio/            ← 可运行桌面应用、原生 DLL、测试、截图、验收原始 JSON
└── v3-native-c/                 ← 纯 C11 工程、独立 sender、受限 DLL、蓝图、验收产物
```

公开源码包**有意不包含**：`.env`、DPAPI 设置/密钥、日志、用户缓存视频、虚拟环境、编译中间对象、旧 v1 艺术缓存备份。验收证据只保留可公开的模型/指标/图像与原生输出，不含任何 API Key 或用户私人媒体。

---

## 6. 快速开始

要求：Windows 10/11 x64。运行 v3 预编译程序无需 Python；运行 v2 需要 Python 3.11+；从源码重编原生部分需要 MSVC 2019+ 与 Windows SDK（脚本默认查找 `D:\vs2019\...\vcvars64.bat`，可按子 README 修改 `VCTOOLS`/脚本路径）。

### 6.1 先体验完整桌面应用 v2

```powershell
cd v2-python-studio
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env      # 填入自己的 AETHER_API_KEY；.env 已被 gitignore
.\.venv\Scripts\python.exe main.py
```

也可以直接双击 `run.bat`（无 `.venv` 时会尝试创建并安装依赖）。已有 `native_core/aether_gpu_core.dll` 可直接使用；要自己重编：

```powershell
cmd /c "cd /d $PWD\native_core && build.bat"
```

打开后：左侧「加载3D指令」→ 选旋转立方体 → 「提前渲染并缓存」→ 完成后切换「AI 输出 / 参考真值 / 左右对照」→「开始播放」离线回放。图片/视频使用原画保真工具模式。纯数学推理需切换算力分工并只加载 8×6 验证三角形。

> 公开包不携带运行时缓存。首次离线体验请先用自己的 API Key 渲染一次；验收截图与报告仍随仓库提供。也可在应用设置里填网关/模型/密钥，保存时用 Windows DPAPI 加密。

### 6.2 体验纯 C11 原生版 v3

```powershell
cd v3-native-c
.\aether_c_gpu.exe --ui
```

界面按钮全部是真实功能：Render builtin 3D、AI verify (WinHTTP)、Save .aeth cache、Authorize overlay、Return to desktop GPU。`aether_c_gpu.exe`、`aether_3d_app.exe`、`aether_hook_stub.dll` 为预编译 Windows x64 二进制，未签名，Windows 可能提示来源未知；可阅读源码后自行用 `cmd /c build.bat` 或 CMake 重建。

AI 按钮需要网关密钥：在 UI 设置或环境变量中提供，或参考 v3 README 的 `--store-key` 流程用 DPAPI 保存。不要将密钥写入脚本后提交。

### 6.3 自动化与验收

```powershell
# v2：40 项测试
cd v2-python-studio
.\.venv\Scripts\python.exe -m unittest discover -s tests -v

# v3：纯本地原生自检、覆盖层最小化自检
cd ..\v3-native-c
.\aether_c_gpu.exe --selftest --out-dir acceptance
.\aether_c_gpu.exe --overlay-selftest --out-dir acceptance

# 真实 API 验收（消耗少量额度；先配置自己的 key）
.\aether_c_gpu.exe --ai-selftest --requests 5 --concurrency 5 --out-dir acceptance
```

完整命令（真实 API 媒体验收、管道双终端、IAT 测试、CMake、截图）在各子 README。

---

## 7. 五条第一性原理

| 原理 | 一句话 | 在代码里的体现 |
|---|---|---|
| **职责分离** | AI 做它擅长的解析与工具调度，确定性内核做必须可复现的像素数学 | 工具信封校验 → `aether_render_3d` / `aether_yuv444_to_rgb_tile` |
| **独立可证伪** | 每个结果都要有一个不由实现者自己评判的参考 | 独立 float64 NumPy 参考、PSNR/MAE/一致率、MSE=0 用 ∞ 而非伪有限数 |
| **时间解耦** | 把慢推理编译成可反复读取的确定性产物 | 原子输出+参考缓存、`CachedPlayback` 零 AI、`.aeth` 连续帧格式 |
| **递进硬化** | 先让思想跑起来，再让它不依赖宿主、可移植、可审计 | v2 Python 产品 → v3 纯 C11 独立重写 → 受限 IAT → VM-only 驱动蓝图 |
| **最小权限** | 有能力不等于应该常驻控制；默认不接管，越权路径宁可不做 | 手动框选二次确认、最小化归还、恢复不重授、不全局注入、不在本机装驱动 |

这些原理的来龙去脉、反常识判断、设计张力与未来可迁移的方法论，全部写在 **[docs/VISION.md](docs/VISION.md)**。

---

## 8. 边界与诚实声明

- **这是 CPU 软件虚拟显卡，不是硬件 GPU 驱动。** C11 核心是真实光栅/像素计算，GDI 是真实 Win32 软件送显；没有加速硬件渲染。
- **v3 的 AI 是指令解析器。** AI 直接产出像素只在 v2 的 8×6 纯数学验证沙盒里实测；不能外推成通用高分辨率纯数学生成器。
- **参考真值是独立项目实现，不是第三方认证 oracle。** 它证明 C 实现符合公开数学规格，不证明规格适合所有场景。
- **v3 YUV 自检是合成探针。** 真实照片/视频保真、量化误差与 30 帧真实 API 验收属于 v2。
- **v3 真实网关压测到 5 并发。** 代码限制并支持 1–100，但没有声称对公共网关完成 100 路真实压力测试。
- **授权采集回填是用户态路径。** 自动测试只用合成图像注入，不读取用户真实桌面；独占全屏/受保护叠加层可能无法采集，会明确报错。
- **驱动蓝图未编译未安装。** `driver_iddcx_blueprint` 是 WDK/测试签名/隔离 VM 条件下才可继续的研究文档。严禁在宿主启用测试签名或安装该模板。
- **v2 媒体保真是量化往返，不是原始 RGB 比特无损。** 见第 3 节两组误差。
- **缓存视频低帧率不等于回放故障。** 源片段只有 10 fps；零 AI 回放不会用生成插帧伪造流畅。RAM 预加载/懒加载参考帧是公开路线图，不是当前已交付特性。

---

## 9. 文档索引

| 文档 | 读它你会得到什么 |
|---|---|
| **[docs/VISION.md](docs/VISION.md)** | 项目的完整思想体系：为什么反着做、六个逆向判断、五条第一性原理、从艺术到确定性的哲学转折、工程克制与未来愿景 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 两代架构图、模块责任、协议、缓存、并发与安全不变量、失败模式、扩展指南 |
| [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md) | 全部真实数据、测试矩阵、复现实验、指标定义、哪些结论不能下 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 近期性能与体验、协议/渲染深化、原生媒体、长期虚拟显示器研究；以及明确的 Non-goals |
| [docs/FAQ.md](docs/FAQ.md) | “这是不是 GPU？”“为什么纯数学只做 8×6？”“视频为什么卡？”“如何换模型/网关？” |
| [docs/PUBLISHING.md](docs/PUBLISHING.md) | GitHub 上传步骤、推荐 About/Topics/Release 文案、隐私与许可证核对 |
| [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md) | 参与方式、安全披露与威胁模型、版本记录 |

---

## 10. 致谢、许可与最后一句话

代码以 **MIT License** 开源。示例照片 `lakeshore_dusk.jpg` 由 **Pedro Lastra** 提供（Unsplash License），示例视频由该照片本地派生；字体使用 SIL OFL，详见 `v2-python-studio/assets/` 内原始归属说明。其余第三方依赖遵循各自许可证。

如果你只记住 AETHER 一件事，希望是这句：

> **AI 可以不确定，但交付必须可验证；把最聪明的部分用于理解世界，把最可靠的部分用于对结果负责。**

—— 这，就是 AETHER 的传奇思路。
