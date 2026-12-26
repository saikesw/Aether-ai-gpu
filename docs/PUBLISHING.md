# GitHub 发布清单

这份清单面向项目所有者，目标是从本文件夹直接创建公开仓库，同时不泄漏密钥、用户缓存或私人媒体。

## 1. 已为你完成的整理

- 统一仓库根为 `aether-ai-gpu/`，包含 `README.md`、`LICENSE`、`.gitignore`、`.gitattributes`、社区文档与 `docs/`。
- v2 放在 `v2-python-studio/`，只复制源码、必要资源、预编译 DLL、测试、工具、自产截图与验收证据。
- v3 放在 `v3-native-c/`，只复制源码、构建脚本、独立 sender、受限 DLL、验收产物、未编译驱动蓝图。
- 排除了 `.venv`、`__pycache__`、`build/`、`build-cmake/`、`*.obj/*.exp/*.lib`、日志、旧临时图片、`.env`、`data/settings.json`、`data/api_key.dpapi`、全部 `data/cache` 和旧 v1 艺术缓存备份。
- **特别排除了开发机上后来出现的用户缓存媒体**（包括名称含 Home 的视频、hash 命名图片等）；它们不属于公开验收四份缓存，也不应上传。
- 总大小约 24 MB（以最终 ZIP/SHA256 清单为准），最大单文件远低于 GitHub 100 MB 限制，不需要 Git LFS。
- 两个子项目 README 的路径已适配统一仓库布局，并注明公开包不携带运行时数据。

## 2. 上传前最后确认（30 秒）

1. **许可证与版权人**：当前 `LICENSE` 为 MIT，版权行是 `Copyright (c) 2026 AETHER Project Contributors`。如希望写你的真实姓名/ID，请在上传前替换这一行；若想用 Apache-2.0、AGPL 等其它许可证，请先替换 LICENSE 并检查依赖/素材兼容性。
2. **个人路径**：公开文档命令使用 `C:\aether-ai-gpu\...` 通用示例；源代码中不硬编码本机用户目录或密钥。若你新增配置/截图，自行检查。
3. **预编译二进制**：`v3-native-c/` 根目录的 exe/dll 与 `v2-python-studio/native_core/aether_gpu_core.dll` 方便直接体验，均未签名。若你只想发布纯源码，可在上传前删除它们；用户按 README 重编即可。不要上传 `build/` 中间目录。
4. **第三方素材**：`v2-python-studio/assets/samples/ATTRIBUTION.md` 已保留照片作者/来源/Unsplash License；字体 `OFL.txt` 已保留。若新增素材，附许可。
5. **运行时数据**：不需要上传任何 `data/`；首次运行会自行创建。验收 JSON/日志/截图可公开，不含 key 或用户私人媒体。

可在解压/整理后的文件夹运行（Windows PowerShell）：

```powershell
Get-ChildItem -Recurse -Force | Where-Object {
  $_.Name -match '^(\.env|settings\.json|api_key\.dpapi|debug\.log)$' -or
  $_.FullName -match '\\data\\(cache|logs)\\|\\\.venv\\|__pycache__'
} | Select-Object FullName
```

预期没有输出。再确认 `.env.example` 存在但 `.env` 不存在。

## 3. 方案 A：GitHub 网页直接上传（不需要本机 git）

1. 登录 GitHub → 右上角 **+ → New repository**。
2. Repository name 建议 `aether-ai-gpu`；Description 可复制下面第 5 节；选择 Public；**不要勾选** Add a README / .gitignore / license，因为文件夹已包含，避免冲突。
3. 创建后进入空仓库页面，点 **uploading an existing file**。
4. 打开本地 `aether-ai-gpu/` 文件夹，**全选其中内容**（不是选上一级 `github-ready/`），拖入上传区域。确保包含隐藏文件 `.gitignore`、`.gitattributes` 与 `v2-python-studio/.env.example`；若网页拖拽漏掉隐藏文件，用 GitHub Desktop 或 git push。
5. Commit message 建议：`Initial open-source release: AETHER v2.0.0 + v3.0.0`。
6. 提交后检查根 README 是否正常渲染图片、目录树是否包含 docs、两个子项目、LICENSE；再创建 Release（第 6 节）。

> GitHub 网页一次拖入整个文件夹通常可行；若浏览器/网络限制，使用 GitHub Desktop 的 “Add local repository” 选择本文件夹后 Publish，或使用 Git 命令行。超过网页单次上传数量时优先用 git/GitHub Desktop。

## 4. 方案 B：Git / GitHub Desktop

本机 PATH 当前没有 `git`，但 GitHub Desktop 安装后自带 Git，也可在安装 Git for Windows 后使用：

```powershell
cd C:\aether-ai-gpu
git init -b main
git add .
git status --short          # 逐项检查，不应出现 .env/data/cache/密钥/日志
git commit -m "Initial open-source release: AETHER v2.0.0 + v3.0.0"
git remote add origin https://github.com/<your-id>/aether-ai-gpu.git
git push -u origin main
```

若误把秘密提交：先在网关吊销/轮换 key，再清理历史；仅 force-push 删除可见提交不等于秘密未泄漏。

## 5. 推荐 GitHub 仓库资料

**About description（选一条）**

- 中文：`把 AI 从画师请下来：LLM 只做指令解析/工具调用，C11 原生内核负责确定性光栅、原画 YUV 重建、独立参考校验与零 AI 回放。`
- English：`AI as a compiler, not a painter: deterministic C11 software GPU, independent reference verification, zero-AI cached playback, and a pure Win32/C11 native rewrite.`

**Topics（逗号分隔逐项添加）**

`ai` `virtual-gpu` `software-renderer` `c11` `win32` `deterministic-rendering` `llm-tool-calling` `rasterizer` `yuv` `gdi` `winhttp` `dpapi` `named-pipes` `pyside6` `python` `verification` `computer-graphics`

**Website**：暂无可留空。**License**：GitHub 应识别 MIT。

## 6. 创建第一个 Release

- Tag：`v3.0.0`（若想突出双版本可写 `v2.0.0-v3.0.0`）。
- Title：`AETHER v2.0.0 + v3.0.0 — AI as Compiler, Pixels by Math`
- 正文可直接使用：

```markdown
## AETHER · AI Virtual GPU

让 AI 负责理解意图，让数学负责落笔。

### Highlights
- v2.0.0 complete PySide6 studio + C11 DLL + real API acceptance + 40 passing tests.
- v3.0.0 self-contained pure C11/Win32 rewrite: binary GPU protocol, `.aeth` heap cache, native WinHTTP concurrency + DPAPI, GDI UI/overlay, Named Pipe sender.
- Independent float64 NumPy reference beside every frame: PSNR, MAE, exact-pixel and channel match rates.
- Measured: C11 vs independent reference PSNR ∞ / MAE 0 / 100% pixel match for cube, media decoder and YUV probe; real AI pure-math pixels 100% on the tiny 8×6 verifiable sandbox.
- Real native WinHTTP+DPAPI: 5/5 concurrent requests succeeded; overlay revoked in 10.058 ms on real minimize in the recorded run.
- Safety by design: manual authorization only, minimize returns control, restore never regrants, no global injection, no driver installed.

Read `docs/VISION.md` for the full design philosophy and `docs/ACCEPTANCE.md` for evidence and honest limits.

License: MIT. Demo photo attribution in `v2-python-studio/assets/samples/ATTRIBUTION.md`.
```

- 发布包建议只附源码 ZIP（GitHub 自动生成）或把整理好的文件夹再压一份 `aether-ai-gpu-open-source-v2-v3.zip`。不需要上传旧 v1 艺术缓存备份、`.env`、DPAPI blob、用户缓存或 `.venv`。

## 7. 上传后建议

- 在 About 右侧启用 Issues、Discussions（可选）；Security Advisory 私下漏洞报告建议启用。
- 加 topics 与社交预览图（可用 `v2-python-studio/docs/screenshots/03-cube-tools-telemetry.png`）。
- 检查 README 相对图片是否加载；若中文文档在 GitHub 正常显示，说明 UTF-8 完好。
- 不要立即开自动依赖机器人或需要写权限的第三方 Action；本包没有承诺任何未运行的 CI workflow。
- 真实网关验收消耗你的额度；公开仓库不需要放你的 API key，其他人用他们自己的 key 复现。

## 8. 发布内容边界

公开包包含真实验收产物（v2 JSON/PNG、v3 报告/PPM/`.aeth`/UI 截图），它们来自项目自己的合成/授权示例素材与真实模型 usage 数值，不含鉴权头、key、用户私人视频或桌面截图。原始开发机保留运行时缓存和旧备份，不在仓库中。 
