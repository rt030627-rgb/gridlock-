# GridLock

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md) | **简体中文**

[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

**零令牌的确定性像素画归一化工具 + 本地工作台。** 从模糊、放大或 JPEG 压缩的图片中恢复干净的像素网格，整理拓扑结构，去掉背景，导出可直接用于游戏的 Indexed PNG、`.gpl` 调色板和 Aseprite JSON —— 全程离线，不使用任何 AI 模型。

![GridLock 工作台 — 猫 Before/After Split](docs/assets/studio-cat-split.png)

![GridLock 工作台 — Q版角色 Before/After Split](docs/assets/studio-chibi-split.png)

## 快速开始

```bash
pip install -e ".[web,app]"   # 工作台 + 原生窗口
gridlock app                  # 启动本地桌面工作台
gridlock snap input.jpg -o output.png   # 零令牌 CLI
```

### 独立桌面应用（无需 Python）

预构建的应用包附在每个 [GitHub Release](https://github.com/rt030627-rgb/gridlock-/releases) 中。

| 平台 | 包 | 要求 |
| :--- | :--- | :--- |
| Windows 10 / 11 x64 | `GridLock-v*-windows-x64.zip` | WebView2 运行时（Windows 11 自带，Windows 10 需从 Microsoft 安装） |
| macOS Apple Silicon | `GridLock-v*-macos-arm64.zip` | macOS 12+ |

解压后运行 `GridLock.exe`（Windows）或 `GridLock.app`（macOS）。

**Windows — 解压前先解除锁定。** 下载的 zip 带有 Mark-of-the-Web。请在 ZIP 文件属性中勾选 **解除锁定**（或执行 `Unblock-File`）后再解压。首次运行出现“Windows 已保护你的电脑”时选 **更多信息** → **仍要运行**。若解压后 Python.Runtime.dll 被拦截，在 PowerShell 中执行
`Get-ChildItem -Path "<解压目录>" -Recurse | Unblock-File`。
（构建未签名。）

**macOS — 首次启动。** 仅做 ad-hoc 签名，未公证（Gatekeeper）。
- **macOS 15（Sequoia）及以上：** 双击一次会被拦截 → *系统设置 › 隐私与安全性* → **仍要打开** → 输入密码确认。
- **macOS 14 及更早：** 右键点击应用 → **打开** → **打开**。
- 高级用户：`xattr -dr com.apple.quarantine /Applications/GridLock.app`。

**更新。** 退出 GridLock，用新的应用包替换应用文件夹（项目保存在 `~/.gridlock`）。
**卸载。** 删除应用文件夹和 `~/.gridlock`（项目、设置、日志）。

**其他平台。** Intel Mac 与 Linux：从源码执行 `pip install -e ".[web,app]"` 后运行 `gridlock app`。

### 校验下载

每个发布附带 `SHA256SUMS.txt`。用 `sha256sum -c SHA256SUMS.txt`（Linux/macOS）或在 PowerShell 中执行 `Get-FileHash .\GridLock-*.zip -Algorithm SHA256` 进行核对。

## 主要功能

### Stage A — 确定性像素归一化（零令牌）

- **A0 背景键 → A1 网格恢复 → A2 单元格采样 → A3 调色板 → A4 拓扑整理 → A5 sel-out**，可逐字节复现。
- **Snap — 自动网格恢复** — FFT 亚 bin 抛物线插值找到小数 pitch（如 1024/48 = 21.333）；带 MDL 单元格惩罚的整数边界 DP 选出网格；高对比度 orphan（1×1 眼睛、腮红、高光）由 OKLab ΔE 保护保留。纯色、棋盘格背景键与 1px JPEG 振铃带去除，使 index 0 透明。
- **Pixelize — 高分辨率直达路径** — 对大插画完全跳过繁重的 Snap 搜索。长边取 `min(target_size, 原始长边)`，短边保持原始宽高比（16:9 → 64×36，不会被压成正方形），并保证 pitch ≥ 1.0。对于超过 1024px 的图片，若 Snap 搜索超出 6 秒预算，会显示专门提示与一键 **Pixelize** 重试按钮。
- **手动网格输入** — `gridlock snap --pitch K|KX,KY` 或 `--grid WxH`（含工作台的 W×H / pitch 输入表单）跳过候选搜索，只执行相位扫描；网格不确定时显示 `ambiguous` 横幅。工作台的 `自动恢复` 返回自动网格并同步输入框。
- **保护蒙版** — 在工作台涂抹要保护的单元格，拓扑整理（clean_topology）不会改动这些单元格。
- **游戏用导出** — Indexed PNG（`IHDR` 颜色类型 3 + `tRNS`，mode `P`，index 0 透明）、GIMP/Aseprite `.gpl`、Aseprite JSON，或三者打包的 `.zip`。工作台导出支持 1× / 4× / 8× 放大（NEAREST）；默认 1× 即原样 Indexed PNG。

### Stage B — 多帧图集

- **多帧胶片条** — 拖入 2 张以上图片会出现胶片条，可用 `+ 添加帧` 追加，并可切换、删除、排序。每帧各自独立保存网格、调色板、undo/redo、手动网格、模式和保护蒙版。
- **调色板锁定（全部帧）** — 将当前调色板一次性（全有或全无）应用到所有帧，并提供进度与取消。
- **兼容 Aseprite 的 `Sheet ZIP`** — `sheet.png` + `sheet.json`（帧坐标随导出倍率 1×/4×/8× 放大）+ `palette.gpl`。

### 便捷功能

- **工作台 4 种语言（EN / KO / JA / ZH）** — 顶栏语言选择器即时切换（无需刷新）并保存；首次访问依据 `navigator.language` 自动判断。
- **剪贴板往返** — `Ctrl+C` 复制结果 PNG（Indexed，所选倍率）；`Ctrl+V` 将图片直接粘贴到工作台（多帧图集中添加为帧）。
- **`gridlock batch` CLI** — 文件夹批量：逐张流式处理，`--recursive` 保留相对子路径，默认跳过已有输出（`--overwrite` 覆盖），支持 `--palette-lock` / `--palette-file`、`--scale 1|4|8`，并输出 JSON 报告。
- **仅本地桌面工作台** — 仅监听 `127.0.0.1` 的三栏原生 JS 工作台，一次性 `#token=` 会话交换、`If-Match` 修订、Origin 白名单。
- **零 copyleft 依赖** — 核心依赖只有 Pillow 与 numpy（仅 MIT/BSD/Apache），`check_licenses.py` 审计完整依赖闭包。

## 基准测试

| 指标 | 结果 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2（`grid_exact`，16 类退化平均） | **88.3%**（0.8828，≥ 80% 通过） |
| 16MP 峰值内存 | **137.5 MB**（< 150 MB，VmHWM 增量 78 MB） |
| 16MP 耗时 | **12.9 s** |
| phase_preview p95 | **29.43 ms**（预算 50 ms） |
| Stage A 1024px | **942.2 ms**（预算 2000 ms） |
| 黄金摘要 | **168 例，0 diff** |
| 测试 | **301 passed**（v0.5.7 的 296 项 ＋ v0.5.8 新增 5 项；安装 playwright 时 301 passed 0 skipped） |
| 依赖许可证审计 | **0 copyleft** |
| 打包应用冒烟测试 | `--smoke-test`（静态 → 会话交换 → Stage A → PNG 导出） |

遗留短板（未对评测集调参，如实记录）：bicubic 25.0%、scale_odd 37.5%、bilinear 62.5%。两类噪声（gaussian_noise 87.5%、salt_pepper 100%）在 v0.2.5 的条件式 A0 3×3 中值后有所改善。

## 结构

| 模块 | 作用 |
| :--- | :--- |
| `gridlock/preprocess.py` | A0：头部上限、alpha / 棋盘格 / 纯色背景判定、混合环去除 |
| `gridlock/grid_recover.py` | A1：轮廓、收缩归一化、FFT + 自相关 + 游程候选、整数边界 DP + MDL λ_cell、成对评估 |
| `gridlock/sampler.py` | A2：面积加权采样、alpha 迟滞、leader 聚类、加权中值 |
| `gridlock/palette.py` | A3：K-Means++、完全链合并、OKLCH 色阶、预设解析、Bayer 抖动 |
| `gridlock/topology.py` | A4 整理（orphan、double-pixel、stray）、A5 sel-out |
| `gridlock/pipeline.py` | Stage A 编排、Pixelize 保持宽高比的尺寸计算、诊断报告（`GLSD1` 摘要） |
| `gridlock/stage_b.py` | Mode A-Sheet、8 道闸门、伸长校正、打包器、Aseprite JSON |
| `gridlock/server/` | FastAPI 本地工作台：上传、实时预览、导出、安全（白名单 · `#token` 交换 · If-Match · Origin）、原生保存桥（`bridge.py`）、打包冒烟测试（`smoke.py`） |
| `gridlock/server/static/` | 工作台外壳（`index.html`, `styles.css`）、`js/app.js`、`js/i18n.js`（EN/KO/JA/ZH 词典） |
| `packaging/` | 桌面应用入口、PyInstaller 规格、图标生成器、发布约束文件 |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `serve` / `app`，退出码 0/2/3/4/5 |
| `gridlock/batch.py` | 文件夹批量：保留相对路径、skip/overwrite、调色板锁定、按文件隔离错误 |
| `gridlock/server/sheet.py` | 多帧图集：帧索引、原子调色板锁定任务、倍率同步图集 ZIP 导出 |
| `scripts/eval_real.py` | Gate A3 观测工具（`split=real`，仅观测） |
| `gridlock/filename_safety.py` | 文件名安全化：Windows 保留设备名、末尾点/空格、路径成分清理 |
| `gridlock/server/progress.py` | Stage A 分步进度（用于 % 加载遮罩，内存中） |
| `gridlock/server/frames.py` | 每帧状态（网格、调色板、蒙版、params、A0 缓存） |
| `gridlock/server/compute.py` | 协作式取消任务注册表（进度、取消、提交锁） |
| `gridlock/server/cache.py` | 每帧阶段缓存键（`source_hash` + `mask_version`） |
| `gridlock/cancel.py` | 取消信号 · 1024px 高分辨率 Snap 时间预算 |

## 开发

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

实现中发现的规格修正记录在 [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md)（A-01 … A-19）。

### 构建桌面应用

```bash
pip install -e ".[web,app]" pyinstaller
python packaging/make_icons.py
pyinstaller packaging/gridlock.spec --noconfirm
dist/GridLock/GridLock --smoke-test smoke.json    # 无头检查
```

推送 `v*` 标签后，`.github/workflows/release.yml` 会执行版本单一来源检查 → 测试 → 许可证审计 → Windows/macOS 构建 → 已构建应用冒烟测试 → 附上 zip 与 `SHA256SUMS.txt` 的 GitHub Release。macOS arm64 zip 在 GitHub 的 `macos-15`（Apple Silicon）runner 上尽力构建。

## 路线图与支持

- **v0.5.8 — 点击结果像素 → 高亮调色板色块** — 当 `保护蒙版`、`背景橡皮` 关闭时，在 Split（右半 After）/After/Grid 视图中**纯点击（位移 ≤ 4px）**结果像素，会在离屏画布上即时采样该 1× 像素（无服务器往返）：`alpha=0` 高亮 `#0`（透明），否则高亮 RGB 一致的调色板索引（没有则取最近色）的 `.picked` 色块，并在调色板下方显示 `已选: #7 · #8A2B1F`。拖动/平移、分割手柄、Before 侧点击均忽略；`Esc`、新上传、切换帧、调色板撤销/重做时清除。i18n 4 种语言 165 键。
- **v0.5.7 — CJK 文件名 · 背景移除开关 · 背景橡皮 · 封闭孔洞提示** — 下载头统一为 RFC 5987（ASCII `filename` 回退＋ UTF-8 `filename*`），导出名沿用源文件主名，ZIP 明确 UTF-8 标志(0x800)，CLI·批量 stdout 重设为 UTF-8(`errors="replace"`) 以免 Windows cp949 控制台崩溃。`移除背景` 开关(`bg_remove: auto | off`)按帧保存并进入缓存键，off 时整图保持不透明。`背景橡皮`（魔法棒，`POST /frames/{fid}/a0-wand`）从点击的源坐标擦除 ΔE ≤ 0.08 的四连通区域，进入同一撤销栈（一次撤销还原）。A0 HITL 第 4 项提示 `enclosed_bg_holes`（被轮廓封闭的纯色背景孔，前景的 0.2%〜15%）只检测，提供应用·忽略·撤销。i18n 4 种语言 163 键。
- **v0.5.6 — 极限速度优化 · 高分辨率自动 Pixelize** — 输出一比特不变地移除 Stage A 瓶颈：A0 纯色背景洪泛填充改为逐角 OKLab 通过判定＋跨度填充(1344×756：11.0 秒 → 0.22 秒)，A4 同色连通域改为行游程＋向量化并查集，双像素试改改为原地进行(448×252：19.4 秒 → 1.9 秒)，A3 k-means 距离改用点积(1e-9 内并列时用精确式复核)，A2 leader 聚类改为平坦排序数组，Pixelize 模式不经 A1 网格搜索直接用 `pixelize_dims` 建网格。金标准 168 例 0 diff(semantic digest 不变)，Gate A1 8/8，Gate A2 grid_exact 0.8828・aligned 0.8109 维持。高分辨率 Snap 上传(长边 > 1024px)立即以 Pixelize 打开并使用当前滑块尺寸(默认 64)，4 语言横幅(「高分辨率图片，已用 Pixelize 快速打开」)提供 **用 Snap 重试**(原 6 秒预算路径)与关闭；≤1024px 不变。进度百分比会缓慢逼近下一步，不再看似卡住。
- **v0.5.5 — A3 权值修复 · A2 少数特征 · A0 HITL 建议** — `complete_linkage_merge` 改为接收每个簇自身的累计权值，`build_ramp` 只保留确实被观测单元格颜色映射到的调色板槽位(金标准 168 例颜色数 1077 → 941)。A2 实现了此前仅声明的 `minority_ratio` / `minority_delta_e`(规范 §5.2)，保留单元格内高对比少数特征作为代表色。A0 仅检测水印、双背景、地面反射三类并显示为 HITL 建议(不自动删除)，Studio 提供应用/忽略与逐帧 Undo，忽略种类按帧记忆。Gate A1 8/8，Gate A2 grid_exact 均值 0.8828(aligned 0.7395 → 0.8109)，金标准 168 中 54 例变动(仅 corrupt，原图 0 diff，平均 aligned 0.8015 → 0.8559，最大 −0.016)。
- **v0.5.0 — A1 网格检测 ablation** — Step 1: `term2` 0/0 防护(纯色前景取中性值 0.5) + coarse 采样 32 → 64 行; Step 4: `term4` 复杂度惩罚 `T4_SCALE = 0.9`(calibration 恢复 2 例，无回归)。Step 2(coarse top3 → top5)与 Step 3(非整数候选门槛)经 calibration 实测后回滚(无改善; 36% 开销 / 损失 1 例)。Gate A1 clean_nearest 100%，Gate A2 grid_exact 均值 0.8828(0.875→)，金标准 168 中 2 例变动(错→对 1，错→错 1)，其余 0 diff。
- **v0.4.5 — Pixelize 宽高比 · 高分辨率提示统一 · 工作台 i18n** — Pixelize 保持原始宽高比（长边 = 目标，短边按比例；16:9 → 64×36，正方形输入逐位一致）/ `E_HIGH_RES_SNAP` 在首次上传和 `+ 添加帧` **两处**都显示相同的专用提示 + 一键 Pixelize 按钮（提示始终在最上层）/ 工作台 EN · KO · JA · ZH — 顶栏语言选择器（即时生效 · 保存 · 自动检测）、`t(key, params)` 占位符、139 键 4 语言一致性测试 / 4 语言 README。
- **v0.4.2 — 预览提速 · UX 修复** — `E_HIGH_RES_SNAP` 专用提示 + 一键 Pixelize 重试（保留的 `File` 在重试、提示关闭或新上传时释放）/ 添加或切换的帧同时显示 3 张候选卡、`bg`、耗时 / `自动恢复` 将网格输入框同步为自动结果 / 每帧 A0 + A1 阶段缓存（键 `source_hash` + `mask_version`）/ 新预览仅抢占同一帧正在运行的预览 / A4 拓扑向量化（256px 精灵 1460 → ~295ms，黄金 168 例 0 diff）。
- **v0.4.1 — 热修复：帧隔离 · 取消** — preview/palette/mask/export 读写请求的 `frame_id` 帧状态（每帧状态、undo/redo 栈、手动网格、模式）/ `+ 添加帧` 与胶片条拖放始终追加，`打开文件` 新建项目 / 协作式取消（`threading.Event`、`POST /jobs/{id}/cancel`，在 A0–A4 与 A1 搜索循环内检查，在提交锁内再次检查）/ Snap 高分辨率（`max(w,h)>1024`）A1 时间预算 6 秒 — 1024 及以下路径逐位不变 / Pixelize 尺寸滑块上限 `min(256, 原始长边)`，在 Pixelize 中应用网格时自动切换到 Snap。
- **v0.4.0 — 6 项实机缺陷修复** — 胶片条切换帧时替换画布、候选与源图（序列守卫）/ 顶层 `%` 分步加载遮罩与取消 / Pixelize 直达上传（`mode=pixelize`，跳过 Snap A1）及 >1024 提示 / Pixelize `target_size > 原图尺寸` 钳制 / 手动 W×H↔pitch 切换自动填入当前值、支持小数 / Ctrl+V 立即显示遮罩并添加多帧，Ctrl+C 复制结果 PNG。
- **v0.3.5 — 全面漏洞审计 · 加固** — 输入边界（CLI `--pitch/--grid`、工作台手动网格）/ `batch` 不重复发现自身输出、符号链接安全、Windows 保留名、大小写冲突 `~2` / 服务器并发锁任务 `409`、提交前取消复查、帧 ID 校验、严格校验 `scale`、ZIP 64MB 上限 / 工作台 UI 锁定期间禁止编辑、删除后胶片条恢复、横幅刷新 / 暂存、fd、RSS 压力复测。
- **已完成：** M0 基线 · M1 Stage A（Gate A1 100%，Gate A2 87.5%）· M2 本地服务器安全 + 性能预算 · M3 Stage B + 导出器 · Desktop Studio (A-17) · v0.1.5 工作台稳定化 · v0.2.0 独立 `.exe` / `.app` 打包 + 自动发布管线 (A-19) · v0.2.5 A1/A0 向量化、条件式噪声去除、工作台压力测试 · v0.3.0 手动网格输入、文件夹批量 CLI、多帧图集工作台 + 原子调色板锁定、Gate A3 观测工具 · v0.3.5 全面审计加固 · v0.4.0 6 项实机缺陷修复 · v0.4.1 帧隔离 + 协作式取消 · v0.4.2 预览缓存 · 抢占取消 · A4 加速 · v0.4.5 Pixelize 宽高比 · 高分辨率提示统一 · 工作台 i18n · v0.5.0 A1 网格检测 ablation · v0.5.5 A3 簇权值合并 · A2 少数特征保留 · A0 HITL 背景建议 · v0.5.6 比特一致提速 · 高分辨率自动 Pixelize · v0.5.7 CJK 文件名 · 背景移除开关 · 背景橡皮 · 封闭孔洞提示 · v0.5.8 点击像素高亮调色板。
- **未采用（v0.3.0 Stretch）：** 二阶导数边界辅助信号 — `bilinear` 从 0.5 升至 0.75，但 `bicubic` 从 0.375 降至 0.25，依“其他类别不得下降”规则被否决（仅用于校准集的实验）。
- **计划：** ComfyUI 自定义节点。

*觉得不错就点 Star 或 sponsor 支持一下吧。*
