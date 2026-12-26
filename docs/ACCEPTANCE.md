# AETHER 验收档案

> 本文只记录实际执行过的测试与真实网关调用，并明确哪些结论不能从中推出。验收日期：2026-12-25（v2 真实 API、v3 原生验收）；开源整理于 2026-12-26，不改变任何指标。  
> 公开源码包不携带 `data/` 运行时缓存、DPAPI 密钥、用户后来导入的私人视频缓存或旧 v1 艺术缓存备份；下列原始证据随仓库保留在子项目目录。

## 1. 环境与可复现性

- Windows x64 开发机，Python 3.11.4 虚拟环境。
- v2：PySide6 Essentials 6.12.1、OpenCV 4.11.0.86、NumPy 1.25.1、Pillow 10.0.0、httpx 0.27.0。
- 原生编译器：MSVC 2019 `cl.exe 19.29.30133`、Windows SDK 10.0.19041；C11 `/O2 /W3`（v3 另加 `/utf-8`）。
- CMake：VS2019 内置 `D:\vs2019\Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe`，Generator `Visual Studio 16 2019` `-A x64`，Release。
- 真实网关：`https://tokenrhythm.studio/v1`；模型 `deepseek-v4.1-flash-1214`。密钥由用户配置，从未写入源码、README、验收日志或截图明文。
- 真实网络与费用会随网关、模型版本、时间变化；下表是一次可追溯实测，不是 SLA。

## 2. v2.0 自动化测试

最终命令：

```powershell
cd v2-python-studio
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

结果：**Ran 40 tests in 11.717s — OK**。

| 测试模块 | 数量 | 实际覆盖重点 |
|---|---:|---|
| `test_schema_renderer.py` | 16 | 原生版本 ABI；工具信封/计数/模式/gamma/色域校验与负例；纯数学像素解析；C11 立方体逐字节 vs 独立 float64；八面体近似误差；纯数学 8×6 参考矩阵；非法索引/缓冲异常；YUV BT.709 limited/full/gamma/缩放/分块等价；真实静图量化误差；PSNR/MAE/一致率手算；隐藏真实 HWND GDI 返回行数；AEGP 编解码/截断；GPU JSON 校验；OBJ 三角化/法线/实际光栅 |
| `test_cache.py` | 5 | RAM 配额/只读/独立读取；Disk 临时文件原子封存、重开、拷贝、删除；参考帧成对写入与双倍预算；缺参考不可完成；不完整/错误 manifest 不可见；缓存库目录保护 |
| `test_engine_fake.py` | 7 | 协议忠实假模型验证真实 C11/参考并行；8 帧媒体工具任务；4 帧立方体工具任务；usage/并发槽/单任务 guard；暂停在途收尾不启新请求；取消中止并清目录；网关失败报错清理；RAM 无磁盘文件；配额在 AI 前拒绝；纯数学 AI 矩阵作输出评分；非法资产被拒绝 |
| `test_media_playback.py` | 4 | 真实示例图片/视频解码、最大边长护栏、采样保持时长、外置/内置指令资产、CachedPlayback 播放/暂停/seek/step/loop/结束 |
| `test_overlay_safety.py` | 6 | 默认不接管；无缓存拒绝；手动拖拽+二次确认精确矩形；Esc 取消；越界/任务栏拒绝；最小化立即归还且恢复不重授；未授权帧忽略 |
| `test_deterministic_modes.py` | 2 | 合成授权区抓取注入→RGB→YUV444→C11 分块回填→独立参考；真实 UI 离屏实例化、三视图、遥测指标瓦片、无艺术策略控件 |

说明：假模型测试只验证编排/并发/缓存/错误处理，**不能替代真实 API 验收**。表中数量为最终测试套件统计，pytest/unittest 输出共 40 项。

### 2.1 指标数学

对 H×W×3 uint8 输出 `a` 与参考 `b`：

- 通道差 `d_i = a_i - b_i`；
- `MSE = mean(d_i²)`，`PSNR = 10·log10(255²/MSE)` dB；
- `MSE=0`：存 `psnr_db=None`，UI 显示 `∞`，不伪造大有限值；
- `MAE = mean(|d_i|)`；
- `pixel_match_percent`：一个像素 R/G/B 三通道全部相等才算一致；
- `channel_match_percent`：单个通道相等比例，另存用于分析；
- `max_abs_diff`：最大通道绝对差；
- 多帧 `psnr_db`：由总平均 MSE 折算（帧数加权功率），不是 dB 简单平均；`min_psnr_db` 是逐帧最小。

公式由单像素差值手算测试校验。例如 4×4×3 零图中仅一像素 R 通道改为 3：MSE=9/48、MAE=3/48、像素一致率 15/16、通道一致率 47/48、PSNR 由上式得出。

## 3. v2.0 真实 API 验收

原始证据：[v2_acceptance.json](../v2-python-studio/docs/acceptance/v2_acceptance.json)（含逐帧 metrics、每任务 usage、工具 trace note、原始 RGB 往返统计）及同目录实际输出/参考/原图 PNG。脚本：[tools/v2_acceptance.py](../v2-python-studio/tools/v2_acceptance.py)。

执行命令：

```powershell
cd v2-python-studio
.\.venv\Scripts\python.exe tools\v2_acceptance.py
```

### 3.1 任务、时延、tokens、费用

| 任务 | 模式/类型 | 帧数·分辨率 | 耗时 s | 请求数 | prompt | completion | total | 估算 CNY | 输出+参考字节 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `v2-3d-cube` 旋转立方体 | tool / draw | 12 · 320×240 | 6.770 | 12 | 10,295 | 2,801 | 13,096 | 0.020746 | 5,532,672 |
| `v2-fidelity-image` lakeshore 静图 | tool / image | 1 · 960×590 | 2.201 | 1 | 505 | 102 | 607 | 0.000537 | 3,398,656 |
| `v2-fidelity-video` lakeshore 16 帧 | tool / video | 16 · 960×590 | 20.633 | 16 | 7,881 | 2,702 | 10,583 | 0.018689 | 54,378,496 |
| `v2-pure-math` AI 纯数学三角 | pure_math / draw | 1 · 8×6 | 9.548 | 1 | 545 | 2,075 | 2,620 | 0.008845 | 544 |
| **合计** | | **30 帧** | | **30** | **19,226** | **7,680** | **26,906** | **0.048817** | **63,310,368 B** |

- 费用来自网关 usage 的估算字段，不是实际账单；v2 没有额外艺术导演主请求，API requests 等于帧数。
- 多帧任务设置并发 5，实际 `workers_executed=5`、`worker_limit=5`。
- 所有任务 `completed`，finalize 读回输出帧与参考帧均通过。缓存文件系统占用约 60.38 MiB（含目录/manifest 等会略高于 payload 字节）。

### 3.2 C11 输出 vs 独立 NumPy float64 参考

| 任务 | PSNR | MAE | 像素一致率 | 通道一致率 | 最大差 |
|---|---:|---:|---:|---:|---:|
| 旋转立方体 12 帧 | ∞（12 帧 MSE 全 0） | 0 | 100% | 100% | 0 |
| 原画图片 1 帧 | ∞ | 0 | 100% | 100% | 0 |
| 原画视频 16 帧 | ∞（16 帧 MSE 全 0） | 0 | 100% | 100% | 0 |
| AI 纯数学像素 vs C11 参考 | ∞ | 0 | 100% | 100% | 0 |

前 3 行衡量 C11 是否忠实实现数学规格；最后一行衡量模型自己算的 48 个像素。两种比较的“被评分对象”不同，不能混读。纯数学真实结果也说明：在这个极小、规则明确、无光照的验证图元上，模型给出了正确输出；不外推到更大图元或复杂光照。

额外数值边界：测试中分面八面体 320×240 某帧 C float32 vs NumPy float64 在一个像素有 1 LSB 差异，PSNR≈101.76 dB、MAE≈4.34×10⁻⁶、像素一致率 99.9987%。所以不声称“所有输入永远比特相等”。

### 3.3 原画保真：两组误差必须分开

RGB24 → 8-bit YUV444p BT.709 limited → RGB24 的量化不可忽略。对原始 OpenCV/Pillow 解码的 960×590 RGB 实测：

| 媒体 | PSNR vs 原始 RGB | MAE | 像素完全一致率 | 通道一致率 | 最大通道差 | 最小逐帧 PSNR |
|---|---:|---:|---:|---:|---:|---:|
| lakeshore_dusk.jpg（1帧） | 52.038845 dB | 0.400975 | 16.0403% | 60.1851% | 2 | 52.038845 dB |
| lakeshore_breathing.mp4（16帧） | 52.004172 dB | 0.404535 | 15.1804% | 59.8141% | 2 | 51.931101 dB |

准确表述：**高保真量化往返，PSNR≈52 dB、最大误差 2，没有风格化或色度下采样**；不是原始 RGB 比特无损。C11 与独立解码器逐字节相同只证明实现一致。YUV444 为全分辨率三平面；媒体产品路径 gamma=1、matrix=0 limited。

### 3.4 验收时开发机缓存记录（不随公开包分发）

| 目录 ID（开发机历史） | 标题 | 类型/模式 | 帧 | 输出+参考字节 |
|---|---|---|---:|---:|
| `20261225-220332-d18a` | ROTATING CUBE · 确定性 3D 指令流 | draw / tool | 12 | 5,532,672 |
| `20261225-220339-00d8` | lakeshore_dusk.jpg | image / tool | 1 | 3,398,656 |
| `20261225-220342-5771` | lakeshore_breathing.mp4 | video / tool | 16 | 54,378,496 |
| `20261225-220404-7dc2` | PURE MATH TRIANGLE · 8×6 | draw / pure_math | 1 | 544 |

四份旧 v1 艺术缓存已整体移出并清空；公开包不含任何运行时缓存。开发机后来由用户操作产生的其它视频/图片缓存属于用户私有数据，绝不进入开源包。截图与验收 JSON 是这四份实测结果的公开证据。

## 4. v3.0 纯 C11 原生验收

原始结果位于 `v3-native-c/acceptance/`；CMake 独立产物结果位于 `v3-native-c/acceptance-cmake/`。

### 4.1 本地原生 selftest — exit 0

```powershell
cd v3-native-c
.\aether_c_gpu.exe --selftest --out-dir acceptance
```

参考 PPM `tests/ref_cube_320x240.ppm`、`tests/ref_yuv_probe_96x64.ppm` 由 v2 已实测的独立 NumPy float64 参考离线生成；v3 运行时纯 C 读原始 PPM，不启动 Python。

| 检查 | 最终结果 |
|---|---|
| 320×240 C11 光栅 vs 独立参考 | PSNR ∞（MSE=0）、MAE 0.000000000000、像素一致率 100%、通道一致率 100%、最大差 0、差异通道 0 |
| 96×64 BT.709 limited YUV444→RGB vs 独立参考 | PSNR ∞、MAE 0、像素一致率 100%、通道一致率 100%、最大差 0 |
| 12 帧流确定性 | 两次 FNV1a64 `6347b6f6b56d965b`，帧字节相同；draws12、presents12；确定性指标 MAE0、像素100% |
| GDI `aether_gdi_present` 隐藏真实 STATIC HWND | 返回 240 行；另有原生 UI 截图验证最终 RGB 颜色 |
| `.aeth` 12 帧 | 文件 2,764,968 B = 64 header + 13×8 offsets + 2,764,800 payload；重开逐帧 memcmp 相等，heap_used 2,764,800 |
| 堆配额拒绝 | limit 65,536 B，单帧230,400 B → `add_result=-4`、`rejected=1`、`heap_used_after=0` |
| `.aeth` 加载配额 | limit 100,000 B 加载 2,764,800 B payload 被拒绝 |

输出文件：`acceptance/cube_frame00.ppm`（230,415 B）、`yuv_probe.ppm`（18,445 B）、`cube_12frames.aeth`。

### 4.2 真实 WinHTTP + DPAPI 并发 — exit 0

先在临时进程环境从 v2 `.env` 读取 key 调 `--store-key`，用 `CryptProtectData` 存为 exe 同目录 `data/api_key.dpapi`（已 gitignore，公开包不含），随后清除环境变量。最终运行没有 `AETHER_API_KEY`：

```powershell
Remove-Item Env:AETHER_API_KEY -ErrorAction SilentlyContinue
.\aether_c_gpu.exe --ai-selftest --requests 5 --concurrency 5 --out-dir acceptance
```

原始证据 `acceptance/ai_selftest_result.txt`：

| 指标 | 最终实测 |
|---|---:|
| key_source | `Windows_DPAPI_blob` |
| 请求 / 成功 / 失败 | 5 / 5 / 0 |
| concurrency_requested / effective | 5 / 5 |
| max_active | 5 |
| total attempts | 5，全部一次 HTTP 200 |
| elapsed | 1,948.746 ms |
| prompt / completion / total tokens | 1,285 / 678 / 1,963 |
| 每请求 latency ms | 1447.724 / 1712.133 / 1948.314 / 1452.862 / 1697.770 |
| 每请求 tokens | 379 / 394 / 461 / 346 / 383 |

全部返回 `tool=aether.render.draw_frame`、`shading=blinn_phong`、vertex24、triangle12、lights3、gamma1、cull0。开发过程还曾用单请求验证 DPAPI 1 路成功（324 tokens、约1.38s）；最终文件记录的是最后一次 5 路运行。网关未向本 C 解析器返回费用字段，因此不报告 CNY。 

原生 UI 的按钮路径也单独实测：`AETH_UI_RUN_AI=1 aether_c_gpu.exe --ui-snapshot ...` 通过同一后台线程真实请求。最终 `acceptance/native_ui_ai.png` 状态栏：`AI OK · WinHTTP 200 · 1497 ms · 1 try · tokens 364 (257+107) · parsed 24v 12t 3l gamma1 cull0 blinn_phong`。这是真实 UI 文本截图，不是后期排版。

边界：参数校验 `requests 1..1000`、`concurrency 1..100`；实测 `--concurrency 101` 输出提示并 exit 2。真实公共网关未做 100 路压测，不把源码上限宣称为真实压测结论。

### 4.3 Named Pipe 独立 sender → 服务端

终端 A 启动 `--pipe-server --out acceptance\pipe_direct.ppm --aeth acceptance\pipe_direct.aeth`，终端 B 执行 `aether_3d_app.exe --frames 12 --width 320 --height 240`：

- sender：built 12 frames 320×240、13,296 B、84 packets；`pipeline send PASS wrote=13296/13296 bytes packets=84 ok=1`，exit 0。
- server：`packets=84 bytes=13296 frames=12 draws=12 presents=12 commands(yuv=0) error=none`；`RESULT PASS ... heap_used=2764800 heap_limit=67108864 last_frame_hash=6347b6f6b56d965b`，exit 0。
- 落盘 PPM 230,415 B、`.aeth` 2,764,968 B；最后帧哈希与本地 selftest 一致，说明跨进程协议送入了同一 C 核心。

### 4.4 仅本项目 IAT 拦截原型

`aether_3d_app.exe --hook-test` 在服务端监听下真实输出：

```text
HOOK_ORIGINAL_BEFORE_ATTACH=0x53545542 (local stub acknowledgement, no GPU traffic)
HOOK_DENY wrong_pid=-2 wrong_token=-3 authorized_after_denials=0
HOOK_ATTACH_OWN_TARGET pid=<own> result=1 authorized=1
HOOK_AFTER_IAT_REDIRECT result=13296 forwarded_calls=1
HOOK_DETACH result=0 restored_original=0x53545542 forwarded_calls=1
HOOK_TEST PASS
```

服务端 `acceptance/hook_server.log` 与直接发送相同：84 packets、12 frames/draws/presents、hash `6347b6f6b56d965b`、堆 2,764,800/67,108,864。 

外部负例：Python 进程 `ctypes.CDLL` 加载 `aether_hook_stub.dll`，传 foreign pid → -2；own pid 错 token → -3；own pid 正确 token 但当前映像 `python.exe` → -4；`aether_hook_is_authorized=0`。证明 allowlist 对非项目宿主生效。它是防误用原型，不是防恶意代码的认证机制。

### 4.5 原生 UI、手动授权、最小化归还

`--overlay-selftest` 最终记录 `acceptance/overlay_selftest_result.txt`：

- selector request=0；真实消息拖拽第一次只产生 pending 宽 200，不授权；第二次点击确认 `overlay_active_after_second_click=1`、`overlay_visible=1`。
- `overlay_exstyle=0x080000a8`，required mask 同样 `0x080000a8`（`WS_EX_TRANSPARENT|WS_EX_NOACTIVATE|WS_EX_TOPMOST|WS_EX_TOOLWINDOW`），style_ok=1。
- 授权 rect `(80,80,200×140)` 与选择一致，工作区 `(0,0,1366×728)` 不含任务栏；授权后已送显1帧。
- 真实 `ShowWindow(main, SW_MINIMIZE)` 后覆盖层隐藏撤销；本次测得从调用到释放 **10.058 ms**。实现同时具备 `WM_SIZE(SIZE_MINIMIZED)` 事件即时归还和独立线程每30ms `IsIconic` 守卫；不承诺每次固定毫秒数。
- `ShowWindow(main, SW_RESTORE)` 后 active=0，`restore_does_not_regrant=1`。

### 4.6 构建验证

- `cmd /c build.bat` 最终 exit 0；根目录 `aether_c_gpu.exe` 250,368 B、`aether_3d_app.exe` 137,728 B、`aether_hook_stub.dll` 97,280 B。预编译二进制在仓库对应位置，源码可重建。
- CMake VS2019 x64 配置与 Release 构建 exit0；CMake 生成 exe 独立 `--selftest --out-dir acceptance-cmake` exit0 PASS，输出 `acceptance-cmake/`。最初 MSBuild 因继承环境中同时存在 `HTTP_PROXY/http_proxy` 等大小写重复变量触发 MSB6001；清空这些变量后构建成功，非源码问题。

## 5. 明确的非结论 / Non-claims

- 不声称 v2/v3 是硬件加速 GPU、内核驱动或可直接安装的显示适配器。
- 不声称 v3 原生工程包含真实照片/视频解码或纯数学推理；真实媒体保真与 AI 直接像素推理属于 v2。
- 不声称公共网关支持任意高并发；仅实测列出的请求数。
- 不声称 C11 与独立参考对所有输入永远零差异；已记录浮点舍入边界与媒体量化误差。
- 不声称独立 NumPy 参考是第三方认证标准；它是独立实现的项目规格 oracle。
- 不声称授权区抓取在自动验收中读取了真实桌面；该路径只用合成注入测试。真实 Qt 覆盖层安全状态机由单测验证，原生 Win32 覆盖层由 selftest 验证。
- 不声称 IAT 原型或 Named Pipe 是强安全边界；仅限本机/本项目受控使用。
- 不声称 IddCx 蓝图已编译或可安装；没有在本机安装驱动、启用测试签名或修改注册表。
