# GridLock

[English](README.md) | [한국어](README.ko.md) | [日本語](README.ja.md) | **简体中文**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/rt030627-rgb/gridlock-?label=release)](https://github.com/rt030627-rgb/gridlock-/releases/latest)
[![Try in Browser](https://img.shields.io/badge/Try%20in%20Browser-Web%20Demo-2ea44f.svg)](https://rt030627-rgb.github.io/gridlock-/)
[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![Zero Copyleft](https://img.shields.io/badge/dependencies-0%20copyleft-brightgreen.svg)](#基准测试)
[![4 Languages](https://img.shields.io/badge/i18n-EN%20%7C%20KO%20%7C%20JA%20%7C%20ZH-blue.svg)](#主要功能)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

> **在导入 Aseprite 或 Pixelorama 之前，把 AI 生成图直接转成可逐像素编辑的真正像素画（1× 索引 PNG、`.gpl` 调色板、精灵表）— 纯本地运行、零 Token。**

![GridLock Studio — 红龙 Snap 候选](docs/assets/0.7.6/01-snap-candidates.png)

**GridLock Studio 0.7.6 — 红龙 Snap 候选。** `449×253` 的 pitch 3.00 候选被选为 *Best*，结果是 16 色 1× 精灵（透明 72%、4,199 ms）。

### ▶ [在浏览器中试用 — 无需安装的 Web 演示](https://rt030627-rgb.github.io/gridlock-/)

**→ https://rt030627-rgb.github.io/gridlock-** · 通过 Pyodide 100% 在客户端运行（图片不会离开浏览器）· 首次加载下载约 25–40MB · 较大或较密的精灵在原生桌面应用中更快。

### ⬇ [下载 — GitHub Releases](https://github.com/rt030627-rgb/gridlock-/releases)

**已验证平台为 Windows x64。** 最新版本 **v0.7.6** 同时提供 Windows x64 zip 和 macOS arm64 zip（CI 构建，未经手动验证）。

### 部件拆分 · Aseprite 图层 · 3D 预览（0.7.6）

![部件拆分 — 高亮建议边界](docs/assets/0.7.6/03-parts-proposal.png)

**部件拆分（Beta）。** *提议部件* 把 1× 精灵拆成部件（这里是 Part 1 29,276 px · Part 2 2,202 px）— 用画笔或 *用线拆分* 修好边界后再导出。

![Aseprite — 导出的 .aseprite 有 6 个图层](docs/assets/0.7.6/12-aseprite-layers.png)

**Aseprite 1.3.18.7 打开的 `.aseprite`** — 每个部件一个图层（Part 1–6），此画面中 Part 4 处于隐藏状态。

![Aseprite 图层切换](docs/assets/0.7.6/13-aseprite-layers.gif)

**在 Aseprite 中开关部件图层。**

![3D 预览 — 立方体旋转](docs/assets/0.7.6/11-3d-cube-rotation.gif)

**3D 预览。** 把 1× 精灵贴到立方体上（512、yaw 93°、pitch −9°）— 可导出旋转 GIF、OBJ ZIP 或 PNG 预览；*放大查看* 会打开更大的窗口。

![3D 预览 — 放大查看](docs/assets/0.7.6/06-3d-large.png)

![GridLock 桌面应用 0.7.6](docs/assets/0.7.6/09-desktop-app.png)

**GridLock 桌面应用（Windows x64）— 0.7.6 UI。**

![GridLock Web 演示 0.7.6 UI](docs/assets/0.7.6/10-web-demo.png)

**Web 演示（GitHub Pages）也是同一套 0.7.6 UI。**

<details>
<summary>更多截图</summary>

![Pixelorama — 1× Indexed PNG opened](docs/assets/02_pixelorama_full.png)

**在 Pixelorama 中直接打开。** 透明棋盘格上的 `672×378` `1×` 索引 PNG — 按 1× 原样打开，一个像素都不糊。

![Pixelorama — 4358% zoom, 1 px grid](docs/assets/03_pixelorama_zoom.png)

**放大到 4358% 的特写。** 头部、眼睛、颈部鳞片、翼爪都保持 1px 锐利网格，用铅笔可逐格编辑。

![GridLock 结果 — 天国场景，448×252 索引像素画](docs/assets/06_heaven_448x252.png)

**`448×252` 的 1× Indexed PNG 结果** — 用同一 ComfyUI 工作流输出的纯色背景插画（`bg_remove=off`），整理为干净的像素精灵调色板。

![部件拆分 — 用线拆分](docs/assets/0.7.6/02-parts-line-split.png)

![部件放大](docs/assets/0.7.6/04-parts-zoom.png)

![3D 预览面板](docs/assets/0.7.6/05-3d-preview.png)

</details>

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

**最新版本（v0.7.6）包含两个 zip：** `GridLock-v0.7.6-windows-x64.zip`（已验证）和 `GridLock-v0.7.6-macos-arm64.zip`（尽力而为的 CI 构建，未经手动验证）。macOS arm64 构建是尽力而为的 CI 任务；当 `macos-15` 运行器未被分配时，发布中不含 macOS zip。

解压后运行 `GridLock.exe`（Windows）或 `GridLock.app`（macOS）。

**Windows — 解压前先解除锁定。** 下载的 zip 带有 Mark-of-the-Web。请在 ZIP 文件属性中勾选 **解除锁定**（或执行 `Unblock-File`）后再解压。首次运行出现“Windows 已保护你的电脑”时选 **更多信息** → **仍要运行**。若解压后 Python.Runtime.dll 被拦截，在 PowerShell 中执行
`Get-ChildItem -Path "<解压目录>" -Recurse | Unblock-File`。
（构建未签名。）

**macOS — 首次启动。** 仅做 ad-hoc 签名，未公证（Gatekeeper）。
- **macOS 15（Sequoia）及以上：** 双击一次会被拦截 → *系统设置 › 隐私与安全性* → **仍要打开** → 输入密码确认。
- **macOS 14 及更早：** 右键点击应用 → **打开** → **打开**。
- 高级用户：`xattr -dr com.apple.quarantine /Applications/GridLock.app`。

**更新。** 退出 GridLock，用新的应用包替换应用文件夹（项目保存在 `~/.gridlock`）。从源码运行时在仓库中执行 `git pull`，依赖有变化时执行 `pip install -e ".[web,app]"`。
**卸载。** 删除应用文件夹和 `~/.gridlock`（项目、设置、日志）。

**其他平台。** Intel Mac 与 Linux：从源码执行 `pip install -e ".[web,app]"` 后运行 `gridlock app`。

### 浏览器演示（无需安装、无需服务器）

同一工作台在 <https://rt030627-rgb.github.io/gridlock-/> 上**完全在浏览器内**运行 — GitHub Pages + Pyodide（Python、NumPy、Pillow 编译为 WebAssembly）。图片不会离开浏览器，没有服务器也不上传。首次访问下载约 25–40MB 运行时（10–20 秒），之后从浏览器缓存加载。浏览器 WASM 比原生慢，细间距（≤ 2.5px）结果可能较慢或触及 Web 时间限制，`gridlock batch` 仅限桌面 — 要全速请用独立应用。

### ComfyUI 自定义节点（手动安装）

GridLock 以本仓库内的自定义节点文件夹形式附带两个 ComfyUI 节点 — **GridLock Normalize** 与
**GridLock Save Assets**。**尚未注册到 ComfyUI Registry**，因此 ComfyUI Manager 无法搜索或自动安装；
请在 `custom_nodes` 中 git clone 安装:

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/rt030627-rgb/gridlock-.git gridlock-
```

重启 ComfyUI 后会出现 **GridLock** 分类（`GridLock Normalize`、`GridLock Save Assets`）。依赖只有
numpy 和 Pillow，ComfyUI 环境已自带。文件夹名保持 `gridlock-`（如上），不要改成 `gridlock`。

- **示例工作流:** [`examples/comfyui_gridlock_workflow.json`](examples/comfyui_gridlock_workflow.json) —
  LoadImage → GridLock Normalize → GridLock Save Assets（+ PreviewImage）。
  示例的 LoadImage 指向 ComfyUI 自带的 `example.png`，有的环境没有这个文件 — 请在 **LoadImage** 节点里选择自己的图片（选择文件／上传）。
- **示例保留默认控件值**（`mode=auto`、`pixelize_size=64`、`bg_model=corner`、清理开关关闭）— 直接 Queue 不会复现下面龙图的干净结果。对下面龙图这类 RGBA 抠图，请设为 **`mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`**，并打开 **`remove_corner_watermark`、`remove_enclosed_holes`、`remove_shadows`** 与 **`remove_specks_max_px=24`**（`alpha_cutoff` 保持 `200`）。没有 alpha 的纯色背景可用 `bg_remove=off` 和合适的 `bg_model`。
- **连接 mask:** 把 `LoadImage` 的 **MASK** 输出接到 `GridLock Normalize` 的 **mask** 输入。ComfyUI
  通过 MASK 而不是 IMAGE 张量传递 RGBA 图像的 alpha；缺少这条连接会丢失 alpha，无法切掉半透明阴影。
- **`alpha_cutoff`**（默认 `200`，`0` = 关闭）: 在 Stage A 之前把 `alpha < 200` 的像素视为透明，去掉烘焙在
  RGBA 抠图中的半透明地面阴影。输出为 1× Indexed PNG（`mode=P`，`tRNS` index 0 — 1 位透明）。
- 可选清理开关默认关闭: `remove_corner_watermark`、`remove_enclosed_holes`、`remove_shadows`、
  `remove_specks_max_px`（`0` = 关闭）。
- 移除文件夹并重启 ComfyUI 后，工作流只显示「缺少节点包 / 未知包」且没有安装按钮 — 重新 clone 到
  `custom_nodes` 即可恢复。
- **更新节点:** `cd ComfyUI/custom_nodes/gridlock- && git pull` 后重启 ComfyUI。
- 无需 ComfyUI 的检查: `python scripts/smoke_comfyui_node.py image.png --out out_dir`。

![ComfyUI 工作流 — 龙图上使用 GridLock Normalize、连接 MASK、alpha_cutoff 200](docs/assets/04_comfyui_workflow.png)

**ComfyUI — 在龙图上运行的示例工作流。** 已连接 `LoadImage.MASK → GridLock Normalize.mask`，`mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`、清理开关开启、`alpha_cutoff=200` → `448×252` 索引输出。

![ComfyUI 工作流 — 纯色背景的天国场景](docs/assets/05_comfyui_workflow_heaven.png)

**同一工作流用于纯色背景场景**（`bg_remove=off`）。

### MCP 服务器 — 让 AI 智能体把 GridLock 当作工具调用

GridLock 也可以作为 **MCP（Model Context Protocol）** 服务器运行，让智能体（Claude Desktop、
Cursor、Codex 等 MCP 客户端）直接以工具方式调用 GridLock。MCP SDK 是可选安装（extra），
核心依赖仍是 numpy + Pillow：

```bash
pip install -e ".[mcp]"
gridlock mcp          # stdio 服务器（stdin/stdout 上的 JSON-RPC）
```

（从源码检出安装 — GridLock 未发布到 PyPI，这个 extra 只存在于本仓库的 `pyproject.toml`。）

在 MCP 客户端配置（例如 Claude Desktop 的 `claude_desktop_config.json`）中加入：

```json
{
  "mcpServers": {
    "gridlock": {
      "command": "gridlock",
      "args": ["mcp"]
    }
  }
}
```

如果 PATH 中没有 `gridlock`，用 `"command": "python", "args": ["-m", "gridlock.cli", "mcp"]`
（或 venv 的 Python）。共 **4 个工具**：

- **`convert`** — 单张图片。`mode="snap"` 恢复网格（可用 `pitch="4"` 或 `grid="32x24"` 跳过检测），
  `mode="pixelize"` 按长边 `size` 像素重采样。
- **`batch`** — 一个文件夹。`recursive`、`overwrite`、`palette_lock` / `palette_file`、
  `pitch_lock` / `pitch`、`scale`、`strict`、`report`。单个文件失败不会中断其余文件。
- **`sheet`** — 精灵表 ZIP（atlas）。`inputs`（文件/文件夹）、`scale`、`atlas_palette_mode`
  （`shared` / `per_frame` / `shared_order`）、`lock_grid`、`recursive`、`pid`。
- **`parts`** — 部件提案 + 导出。`format="zip"`（每个部件 1× PNG + `palette.gpl` + `parts.json`）
  或 `"aseprite"`（多图层）、`pitch` / `grid`、`max_parts`、`min_part_px`、`target_parts`。

所有工具返回与 CLI `--json` 相同的 JSON 契约（见下方“CLI 退出码”）：`ok`、`command`、
`exit_code`、`input`、`outputs`、`pitch`、`palette_count`、`warnings`、`mixel_warning`，失败时
`error: {code, message}`——原因码和退出码也相同。网格不确定或批量部分失败时返回 `ok: false,
exit_code: 3`（批量附带 `outcome: "partial_failure"`），而不是传输错误。未安装 extra 时运行
`gridlock mcp` 会以 `E_MCP_MISSING` 和退出码 2 提示安装命令。

### 校验下载

每个发布附带 `SHA256SUMS.txt`。用 `sha256sum -c SHA256SUMS.txt`（Linux/macOS）或在 PowerShell 中执行 `Get-FileHash .\GridLock-*.zip -Algorithm SHA256` 进行核对。

## 主要功能

### Stage A — 确定性像素归一化（零令牌）

- **A0 背景键 → A1 网格恢复 → A2 单元格采样 → A3 调色板 → A4 拓扑整理 → A5 sel-out**，可逐字节复现。
- **A2 少数特征 · A3 加权合并** — 单元格内高对比度的少数像素（1×1 眼睛、高光）保留为单元代表色；调色板合并使用聚类的累计权重，小而真实的颜色得以保留。
- **Snap — 自动网格恢复** — FFT 亚 bin 抛物线插值找到小数 pitch（如 1024/48 = 21.333）；带 MDL 单元格惩罚的整数边界 DP 选出网格；高对比度 orphan（1×1 眼睛、腮红、高光）由 OKLab ΔE 保护保留。纯色、棋盘格背景键与 1px JPEG 振铃带去除，使 index 0 透明。
- **Pixelize — 高分辨率直达路径** — 对大插画完全跳过繁重的 Snap 搜索。长边取 `min(target_size, 原始长边)`，短边保持原始宽高比（16:9 → 64×36，不会被压成正方形），并保证 pitch ≥ 1.0。对于超过 1024px 的图片，若 Snap 搜索超出 6 秒预算，会显示专门提示与一键 **Pixelize** 重试按钮。
- **手动网格输入** — `gridlock snap --pitch K|KX,KY` 或 `--grid WxH`（含工作台的 W×H / pitch 输入表单）跳过候选搜索，只执行相位扫描；网格不确定时显示 `ambiguous` 横幅。工作台的 `自动恢复` 返回自动网格并同步输入框。
- **固定调色板匹配** — `gridlock snap --palette-file P`（`pixelize`、`sheet` 与 MCP 的 `convert`/`sheet` 工具同样支持）只使用 `.gpl` / Lospec `.hex` / `.pal` 调色板文件中的颜色转换：所有不透明像素都是该文件的颜色，输出调色板也与文件一致，`--json` 中带 `palette_source: "file"` 和 `palette`。文件不存在或为空时退出码 2（`E_PALETTE_FILE`）。
- **整套统一 pitch** — `gridlock sheet --pitch K[KX,KY]`（显式指定）或 `--pitch-lock`（取第一帧的 pitch）让所有帧用同一 pitch 采样，相位仍逐帧扫描；`sheet.json` 记录 `pitch_locked`、`pitch`、`pitch_source`。不能与 `--lock-grid`（pitch+相位）同时使用（退出码 2 `E_BAD_SHEET_OPTION`）。
- **脚底基线对齐** — `gridlock sheet --align-baseline` 把所有帧最低的不透明行（脚）对齐到同一条地面线，画布高度统一，`sheet.json` 记录 `baseline_aligned`、`baseline` 和逐帧 `baseline_shifts`（`--json` 也有）。
- **瓦片接缝检查** — `gridlock seam tile.png ...`（文件或文件夹）把瓦片首尾相接，比较左右与上下边缘：每对边缘给出 `compared`、`mismatch`、`mismatch_ratio`、`max_delta_e` 与最多 64 个 `positions`，以及 `seamless`。无缝 exit 0，有缝 exit 4（`EXIT_GATE`）；`--tol` 允许 OKLab 色差，`--report` 写出 JSON。
- **引擎元数据导出** — `gridlock sheet --engine godot` 会在 `sheet.png`、`sheet.json`、`palette.gpl` 旁加入 Godot 4 的 `SpriteFrames` 资源 `sheet_frames.tres`（每帧一个 `AtlasTexture`，region 随图集缩放）；`--engine-animation NAME`（默认 `default`）、`--engine-fps 5`、`--engine-no-loop`。`sheet.json` 的 meta 记录 `engine`。
- **高密度网格时间上限** — Snap 网格达到 65,536 格以上时（噪声、周期纹理没有自然终点），Stage A 有 20 秒预算；超时会在下一个阶段边界或 k-means 迭代处停下并记录原因：CLI `--json` 的 `E_SNAP_BUDGET` 错误（exit 7）带 `budget: {reason, phase, budget_s, elapsed_s, grid}`，Studio 返回 `E_DENSE_GRID_BUDGET` 与同样的 `budget`。普通网格不受影响；这是上限＋记录，不是宣称的加速。
- **3D 面映射预览** (`gridlock view3d`, Studio → *3D 预览*) — 把 1× 精灵贴到立体（立方体、长方体、平面、八面体，最近邻采样，每个面都铺满整张精灵）上查看旋转预览；可导出 `.obj` + `.mtl` + 1× `texture.png`（ZIP）或旋转 GIF（默认 24 帧、12 fps → 2 秒循环、256×256）。Studio 路径：`GET /api/projects/{pid}/frames/{fid}/view3d?shape=&yaw=&pitch=&size=`、`POST …/view3d/export?format=png|gif|obj`。
- **质量 lint**（确定性通过/失败，无评分）— 每次 Stage A 在报告与 `--json` 中记录 `quality_lint`（`checks`, `failed`, `pass`, `advisory`, `validation`）：孤立斑点、1×1 棋盘格、细节丢失、拓扑修复次数、触边、调色板超限。在经人工评估集验证之前仅作**参考**（`scripts/lint_validate.py`，门槛：n ≥ 20、平衡准确率 ≥ 0.75、漏检率 ≤ 0.20，记录于 `reports/lint_validation.json`）——此前不要用于自动判定。
- **保护蒙版** — 在工作台涂抹要保护的单元格，拓扑整理（clean_topology）不会改动这些单元格。
- **游戏用导出** — Indexed PNG（`IHDR` 颜色类型 3 + `tRNS`，mode `P`，index 0 透明）、GIMP/Aseprite `.gpl`、Aseprite JSON，或三者打包的 `.zip`。工作台导出支持 1× / 4× / 8× 放大（NEAREST）；默认 1× 即原样 Indexed PNG。

### 背景 & 编辑工具

- **A0 HITL 提示 4 种** — 角落水印、双层背景、地面倒影、封闭背景孔洞（轮廓内被围住的纯色背景，占前景 0.2%〜15%）只做检测并以建议呈现。不会自动删除：可应用、忽略（按帧记忆）或撤销。
- **移除背景开关** — `bg_remove: auto | off` 按帧保存并进入缓存键；`off` 时整幅图像保持不透明。
- **背景橡皮（魔法棒）** — 点击位置的 4 连通区域（OKLab ΔE ≤ 0.08）进入同一撤销栈，一次撤销即可还原。
- **点击结果像素 → 高亮调色板色块** — 保护蒙版与背景橡皮关闭时，纯点击（位移 ≤ 4px）After 侧像素，立即读取该 1× 像素并强调对应色块（`alpha=0` 为 `#0`），调色板下方显示 `已选: #7 · #8A2B1F`。

### Stage B — 多帧图集

- **多帧胶片条** — 拖入 2 张以上图片会出现胶片条，可用 `+ 添加帧` 追加，并可切换、删除、排序。每帧各自独立保存网格、调色板、undo/redo、手动网格、模式和保护蒙版。
- **调色板锁定（全部帧）** — 将当前调色板一次性（全有或全无）应用到所有帧，并提供进度与取消。
- **兼容 Aseprite 的 `Sheet ZIP`** — `sheet.png` + `sheet.json`（帧坐标随导出倍率 1×/4×/8× 放大）+ `palette.gpl`。
- **图集调色板模式** — `shared`（默认）把所有帧锁定到一个调色板；`per_frame` 让每帧保留自己的颜色（≤255 色则索引，否则 RGBA），写出 `palettes/NNN_*.gpl`，可在工作台、API/Web 桥接与 `gridlock sheet --atlas-palette-mode per_frame` 中使用。

![Sheet ZIP 的 per_frame 图集调色板模式 — 天国、食物、武器、龙](docs/assets/07_sheet_per_frame.png)

**`per_frame` 调色板的 Sheet ZIP** — 天国、食物、武器、龙四帧在同一张图集中各自保留颜色。

### 部件分割（测试版）— 一张精灵图拆成命名图层

- **部件分割面板**（右侧面板 → `部件分割（测试版）`，默认折叠）— 从 1× 精灵图提议部件、修正边界后导出；原图不会被修改。
- **部件提议** — 尺度自适应 watershed 提议（目标部件数 / 最大部件 / 最小像素），`重置`重新提议，`撤销`/`重做` 40 步。
- **用线分割 · 边界画笔 · 新建部件** — 在部件上画线分割（所画线的像素本身即切线，开口端沿部件内最短路径延伸到边界）、把边界像素移到另一部件、新建部件。
- **合并所选 · 删除所选 · 隐藏 · 重命名** — 勾选部件后合并或删除（被删部件的像素并入共享边界最长的相邻部件，最后一个部件不可删除，可撤销）、眼睛图标隐藏单个部件、点击名称改名。删除的编号不再复用，只有重新提议/重置才从 1 开始。
- **导出** — `.aseprite`（每个部件一个图层，UTF-8 图层名）与 **部件 ZIP**（每部件 1× Indexed PNG + `palette.gpl` + `parts.json`）。所有编辑都保持分区不变式（每个不透明像素恰好属于一个部件）。

### 便捷功能

- **工作台 4 种语言（EN / KO / JA / ZH）** — 顶栏语言选择器即时切换（无需刷新）并保存；首次访问依据 `navigator.language` 自动判断。
- **剪贴板往返** — `Ctrl+C` 复制结果 PNG（Indexed，所选倍率）；`Ctrl+V` 将图片直接粘贴到工作台（多帧图集中添加为帧）。
- **`gridlock batch` CLI** — 文件夹批量：逐张流式处理，`--recursive` 保留相对子路径，默认跳过已有输出（`--overwrite` 覆盖），支持 `--palette-lock` / `--palette-file`、`--pitch-lock` / `--pitch K[KX,KY]`（整个文件夹统一间距：第一张成功帧或指定值）、`--scale 1|4|8`。单个文件失败时继续处理其余文件，并记录失败原因（`error_code`、`error_message`），输出 JSON 报告。`--json` 增加 `outcome`（`ok` / `ambiguous` / `partial_failure` / `failed`）、`summary` 和逐文件的 `files` 列表。
- **仅本地桌面工作台** — 仅监听 `127.0.0.1` 的三栏原生 JS 工作台，一次性 `#token` 片段会话交换、`If-Match` 修订、Origin 白名单。
- **零 copyleft 依赖** — 核心依赖只有 Pillow 与 numpy（仅 MIT/BSD/Apache），`check_licenses.py` 审计完整依赖闭包。

## 游戏工具导入指南

- **Aseprite** — 用 `File → Open` 打开 `1×` 索引 PNG，用 `Palette → Load Palette` 载入 `.gpl`。精灵表用 `Sheet ZIP`（`sheet.png` + `sheet.json` + `palette.gpl`）作为 Aseprite 表导入。

![在 Aseprite 中打开龙的 1× Indexed PNG 与调色板](docs/assets/08_aseprite_dragon.png)

**直接打开龙导出的 Aseprite** — 左侧调色板与精灵颜色一致。
- **Pixelorama（免费开源）** — 把 `1×` PNG 和 `.gpl` 直接拖入窗口。精灵表用 `Spritesheet (new project)` 选择 `sheet.png`。
- **Godot / Unity** — 以 Nearest 过滤（Point，关闭 mipmap）导入 `1×` 索引 PNG，用 `sheet.json` 的帧矩形构建动画。

## 常见问题

<details>
<summary>Windows — 首次启动时被阻止</summary>

下载的 zip 带有 Mark-of-the-Web。请在 ZIP 属性中勾选 **解除锁定**（或运行 `Unblock-File .\GridLock-v*.zip`）后再解压。首次运行若出现“Windows 已保护你的电脑”→ **更多信息** → **仍要运行**。解压后若 `Python.Runtime.dll` 仍被阻止，请在 PowerShell 中运行 `Get-ChildItem -Path "<解压目录>" -Recurse | Unblock-File`。
</details>

<details>
<summary>macOS — Gatekeeper 无法打开应用</summary>

仅做 ad-hoc 签名（无公证）。macOS 15（Sequoia）及以上：尝试打开一次 → *系统设置 › 隐私与安全性* → **仍要打开** → 确认密码。macOS 14 及更早：右键点击应用 → **打开** → **打开**。或运行 `xattr -dr com.apple.quarantine /Applications/GridLock.app`。
</details>

<details>
<summary>大图以 Pixelize 打开 — 如何强制 Snap</summary>

长边超过 1024px 的图片会走快速的 Pixelize 路径。点击横幅中的 **用 Snap 重试** 可执行完整网格搜索（6 秒预算），或手动输入 `W×H` / pitch。
</details>

<details>
<summary>导出文件名乱码或韩文文件名问题</summary>

自 v0.5.7 起下载头使用 RFC 5987（`filename` ASCII 回退 + UTF-8 `filename*`），ZIP 成员带 UTF-8 标志（0x800），Windows 上韩文/CJK 文件名也可正常往返。若仍乱码请提 Issue。
</details>

## 基准测试

| 指标 | 结果 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2（`grid_exact`，16 类退化平均） | **88.3%** (0.8828) · aligned **81.1%** (0.8109) |
| 16MP 峰值内存 | **137.5 MB**（< 150 MB，VmHWM 增量 78 MB） |
| 16MP 耗时 | **12.9 s** |
| phase_preview p95 | **29.43 ms**（预算 50 ms） |
| Stage A 1024px | **942.2 ms**（预算 2000 ms） |
| 黄金摘要 | **168 cases (0 diff)** |
| 测试 | 本地 **753 passed · 4 skipped**（含 Playwright 与可选 MCP extra；缺失的一方跳过）— `python3 -m pytest tests -q` |
| 依赖许可证审计 | **0 copyleft** |
| 打包应用冒烟测试 | `--smoke-test`（静态 → 会话交换 → Stage A → PNG 导出） |

遗留短板（未对评测集调参，如实记录）：bicubic 25.0%、scale_odd 37.5%、bilinear 62.5%。两类噪声（gaussian_noise 87.5%、salt_pepper 100%）在 v0.2.5 的条件式 A0 3×3 中值后有所改善。

**已知限制 (v0.7.6):**

- macOS arm64 包仅由 CI 构建（`macos-15` 运行器，`continue-on-error`），未经手动验证；已验证平台为 Windows x64。**v0.7.6 包含 macOS arm64 zip**（CI 构建，未经手动验证）。
- ComfyUI 自定义节点为手动 `git clone` 安装，已提交 ComfyUI Registry，但**尚未 Active**（仍在审核）—— 目前还不能通过 ComfyUI Manager 安装。
- 示例工作流以默认控件值发布（注意：指向 ComfyUI 的示例图片，默认值不适合抠图）；若是 RGBA 抠图，请设 `mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`、打开清理开关、`alpha_cutoff=200`，并连接 `LoadImage.MASK → GridLockNormalize.mask`。

## CLI 退出码

所有子命令（`snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app`）都支持
`--json`：在 stdout 输出一个 JSON 对象（`ok`、`command`、`exit_code`、`input`、`outputs`、
`pitch`、`palette_count`、`warnings`、`mixel_warning`，失败时还有 `error`）。退出码说明失败的*原因*：

| 代码 | 含义 |
| :--- | :--- |
| `0` | 成功 |
| `1` | 仅 `serve` / `app`：应用窗口或本地服务器未能启动（`mcp`：服务器启动失败） |
| `2` | 参数/选项错误（`E_BAD_GRID_OVERRIDE`、`E_INPUT_FORMAT`、`E_INPUT_NOT_DIR`、`E_BAD_SCALE` …） |
| `3` | 网格不确定（`snap`）／批量中有失败或不确定的帧（批量 `--json` 用 `outcome` 区分 `ok`、`ambiguous`、`partial_failure`、`failed`） |
| `4` | 门禁检查失败 — `seam` 发现瓦片接缝（`EXIT_GATE`） |
| `5` | 意外的内部错误（`E_INTERNAL`） |
| `6` | 输入文件或文件夹不存在（`E_INPUT_NOT_FOUND`） |
| `7` | 转换失败（`E_SNAP_BUDGET`、Stage A 错误） |
| `8` | 输出文件无法写入（`E_OUTPUT_WRITE`） |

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
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app` / `mcp`，`--json`，退出码 0/1/2/3/4/5/6/7/8 |
| `gridlock/mcp_server.py` | MCP 服务器（可选 extra `.[mcp]`）：4 个工具 `convert` / `batch` / `sheet` / `parts`，与 `--json` 相同的 JSON 契约 |
| `gridlock/mcp_tools.py` | 不依赖 SDK 也能调用的 MCP 工具本体：运行 CLI `--json` 路径 + `parts` 提案/导出（zip · aseprite） |
| `gridlock/parts_export.py` | Parts ZIP / `.aseprite` 共用构建器（Studio 与 MCP 生成相同字节） |
| `gridlock/batch.py` | 文件夹批量：保留相对路径、skip/overwrite、调色板锁定、间距锁定（`--pitch-lock` / `--pitch`）、按文件隔离错误并记录原因代码 |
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

- **v0.7.6 — 补丁：部件 `.aseprite` 导出 · 显示错误原因 · 同步 Web 演示外壳** — 桌面保存桥接现在允许 `.aseprite`（此前扩展名白名单缺失，导致 *Export .aseprite* 以 `E_EXT` 失败），部件导出提示会显示真实原因，桥接把失败写入 `~/.gridlock/logs/app.log`；GitHub Pages 外壳（`gridlock/web/index.html`）也与 0.7.5 Studio UI（单行提示、逐面纹理、3D 放大预览）同步。测试 751 → 753。包版本 `0.7.6`。
- **v0.7.5 — 整套一致性 · 3D 预览 · 质量检查 · 高密度网格预算与候选延迟计算 · UI 文案与 i18n 清理** — 固定调色板匹配（`--palette-file`）、整套统一间距（`sheet --pitch` / `--pitch-lock`）、脚底基线对齐（`--align-baseline`）、瓦片接缝检查（`gridlock seam`）、Godot `.tres` 元数据导出（`sheet --engine godot`）、3D 预览（`gridlock view3d`、Studio 3D 预览与逐面纹理、OBJ/GIF 导出）、确定性 `quality_lint`（仅建议 — 验证待定）、高密度网格 20 秒上限与原因记录、候选延迟计算（点击计算·缓存·失败重试）、4 语言 UI 文案与 i18n 清理（单行提示 + 工具提示详情、本地化的文件选择）。测试 632 → 751。包版本 `0.7.5`。
- **v0.7.0 — CLI 自动化（JSON + 退出码）· 文件夹批量 · MCP 服务器** — 所有 CLI 命令都支持 `--json`（一个对象：`ok`、`command`、`exit_code`、`input`、`outputs`、`pitch`、`palette_count`、`warnings`、`mixel_warning`、`error{code,message}`），并以原因区分的退出码结束（0 成功、2 输入错误、3 网格不确定·批量部分失败、6 文件不存在、7 转换失败、8 输出写入失败）。`gridlock batch` 转换整个文件夹（可选 `--recursive`），单个文件失败时继续并记录每个失败的 `error_code` / `error_message`，新增锁定整个文件夹间距的 `--pitch-lock` / `--pitch`（与 `--palette-lock` 并列），以及 `--json` 的 `outcome`（`ok` / `ambiguous` / `partial_failure` / `failed`）·`summary`·`files`。可选安装的 **MCP 服务器**（`gridlock mcp`，extra `.[mcp]`）以相同的 JSON 契约提供 4 个工具 — `convert`、`batch`、`sheet`、`parts`。旧代码清理、`mixel_warning_failed` 不再静默吞掉而是记录、修正 tautology 测试。测试 584 → 632。包版本 `0.7.0`。
- **v0.6.5 — 部件分割(测试版) · mixel 诊断 · 图集 `lock_grid` · `shared_order` 调色板模式 · 折叠面板** — 从 1× 精灵图提议部件、用线分割（线自身像素即切线，端部走最短路径）、边界画笔、合并 / 删除（像素并入最长边界邻居，可撤销）/ 隐藏 / 重命名、.aseprite + 部件 ZIP 导出；删除的编号不复用。`mixel_warning` 标出两色混合格（仅诊断，golden 0 diff，Pixelize 中关闭），`--lock-grid` 让图集所有帧按第 0 帧网格采样，`shared_order` 锁定第 0 帧调色板槽位并把新颜色追加到末尾，右侧面板为折叠式。测试 437 → 584。包版本 `0.6.5`。
- **v0.5.9 — MotW 对话框本地化 · 浏览器演示（GitHub Pages + Pyodide）** — Windows 的 `Python.Runtime.dll` Mark-of-the-Web 启动错误对话框现在遵循 OS UI 区域设置（默认英语，仅 `ko` 时为韩语）。零服务器 Web 演示用 Pyodide（固定 314.0.8，Python 3.14 + NumPy + Pillow WASM）在浏览器中运行同一工作台：相同 API 的内存 `WebBridge`（上传、Snap/Pixelize、A0 HITL、橡皮、蒙版、调色板、帧 + Sheet ZIP、调色板锁定、PNG/.gpl/ZIP 导出、4 种语言）、首次加载约 25–40MB 且仅本地处理的提示、Web 模式横幅与细间距提示（链接到桌面 Releases）、无 SharedArrayBuffer 的单 Web Worker `postMessage`、`scripts/build_web.py` 与 GitHub Pages 工作流。核心：为 wasm32 numpy 将 `topology.py` 游程长度转为 `np.intp`（金标准 168 例 0 diff）。测试 301 → 314。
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
- **已完成：** M0 基线 · M1 Stage A（Gate A1 100%，Gate A2 87.5%）· M2 本地服务器安全 + 性能预算 · M3 Stage B + 导出器 · Desktop Studio (A-17) · v0.1.5 工作台稳定化 · v0.2.0 独立 `.exe` / `.app` 打包 + 自动发布管线 (A-19) · v0.2.5 A1/A0 向量化、条件式噪声去除、工作台压力测试 · v0.3.0 手动网格输入、文件夹批量 CLI、多帧图集工作台 + 原子调色板锁定、Gate A3 观测工具 · v0.3.5 全面审计加固 · v0.4.0 6 项实机缺陷修复 · v0.4.1 帧隔离 + 协作式取消 · v0.4.2 预览缓存 · 抢占取消 · A4 加速 · v0.4.5 Pixelize 宽高比 · 高分辨率提示统一 · 工作台 i18n · v0.5.0 A1 网格检测 ablation · v0.5.5 A3 簇权值合并 · A2 少数特征保留 · A0 HITL 背景建议 · v0.5.6 比特一致提速 · 高分辨率自动 Pixelize · v0.5.7 CJK 文件名 · 背景移除开关 · 背景橡皮 · 封闭孔洞提示 · v0.5.8 点击像素高亮调色板 · v0.5.9 MotW 区域对话框 · 浏览器演示。
- **未采用（v0.3.0 Stretch）：** 二阶导数边界辅助信号 — `bilinear` 从 0.5 升至 0.75，但 `bicubic` 从 0.375 降至 0.25，依“其他类别不得下降”规则被否决（仅用于校准集的实验）。
- **v0.6.0 — ComfyUI 自定义节点 · Sheet ZIP 图集调色板模式 · 比特一致的提速** — 手动安装的 ComfyUI 节点（`GridLock Normalize`、`GridLock Save Assets`；默认 `alpha_cutoff=200`，示例工作流已连接 `LoadImage.MASK → mask`）、Sheet ZIP `shared` / `per_frame` 图集调色板模式 + `gridlock sheet` CLI、比特一致的 1.9×–4.2× 桌面 / 2.1×–2.6× WASM 提速。包版本 `0.6.0`。

完整里程碑（v0.1.0 → v0.7.6）：[`CHANGELOG.md`](CHANGELOG.md)。

*觉得不错就点 Star 或 sponsor 支持一下吧。*
