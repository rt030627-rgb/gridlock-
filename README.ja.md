# GridLock

[English](README.md) | [한국어](README.ko.md) | **日本語** | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/rt030627-rgb/gridlock-?label=release)](https://github.com/rt030627-rgb/gridlock-/releases/latest)
[![Try in Browser](https://img.shields.io/badge/Try%20in%20Browser-Web%20Demo-2ea44f.svg)](https://rt030627-rgb.github.io/gridlock-/)
[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![Zero Copyleft](https://img.shields.io/badge/dependencies-0%20copyleft-brightgreen.svg)](#ベンチマーク)
[![4 Languages](https://img.shields.io/badge/i18n-EN%20%7C%20KO%20%7C%20JA%20%7C%20ZH-blue.svg)](#主な機能)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

> **AI生成画像をAsepriteやPixeloramaでそのまま編集できる本物のドット絵（1× Indexed PNG・`.gpl`パレット・スプライトシート）に変換 — 完全ローカル・0トークン。**

![GridLock Studio — レッドドラゴンの Snap 候補](docs/assets/0.7.6/01-snap-candidates.png)

**GridLock Studio 0.7.6 — レッドドラゴンの Snap 候補。** `449×253` の pitch 3.00 候補が *Best* に選ばれ、結果は 16 色の 1× スプライト（透明 72%、4,199 ms）。

### ▶ [ブラウザで試す — インストール不要の Web デモ](https://rt030627-rgb.github.io/gridlock-/)

**→ https://rt030627-rgb.github.io/gridlock-** · Pyodide で 100% クライアント実行（画像はブラウザの外に出ません） · 初回は約 25–40MB のダウンロード · 大きい／細かいスプライトはネイティブのデスクトップアプリのほうが速いです。

### ⬇ [ダウンロード — GitHub Releases](https://github.com/rt030627-rgb/gridlock-/releases)

**検証済みプラットフォームは Windows x64 です。** 最新リリース **v0.7.6** は Windows x64 zip と macOS arm64 zip の両方を添付しています（CI ビルド、手動検証なし）。

### パーツ分割 · Aseprite レイヤー · 3D プレビュー（0.7.6）

![パーツ分割 — 提案された境界](docs/assets/0.7.6/03-parts-proposal.png)

**パーツ分割 (Beta)。** *パーツ提案* で 1× スプライトをパーツに分けます（ここでは Part 1 29,276 px・Part 2 2,202 px）— ブラシや *線で分割* で境界を直してから書き出します。

![Aseprite — 書き出した .aseprite の 6 レイヤー](docs/assets/0.7.6/12-aseprite-layers.png)

**Aseprite 1.3.18.7 で開いた `.aseprite`** — パーツごとに 1 レイヤー（Part 1–6）、この画面では Part 4 が非表示です。

![Aseprite レイヤーの切り替え](docs/assets/0.7.6/13-aseprite-layers.gif)

**Aseprite でパーツレイヤーを切り替えるところ。**

![3D プレビュー — キューブ回転](docs/assets/0.7.6/11-3d-cube-rotation.gif)

**3D プレビュー。** 1× スプライトをキューブに貼った状態（512、yaw 93°、pitch −9°）— 回転 GIF・OBJ ZIP・PNG プレビューで書き出せます。*大きく表示* はより大きいウィンドウで開きます。

![3D プレビュー — 拡大表示](docs/assets/0.7.6/06-3d-large.png)

![GridLock デスクトップアプリ 0.7.6](docs/assets/0.7.6/09-desktop-app.png)

**GridLock デスクトップアプリ（Windows x64）— 0.7.6 UI。**

![GridLock Web デモ 0.7.6 UI](docs/assets/0.7.6/10-web-demo.png)

**Web デモ（GitHub Pages）も同じ 0.7.6 UI です。**

<details>
<summary>スクリーンショットをもっと見る</summary>

![Pixelorama — 1× Indexed PNG opened](docs/assets/02_pixelorama_full.png)

**Pixelorama で開いたところ。** 透明チェックボード上の `672×378`、`1×` Indexed PNG — 1×のまま開き、1ドットも潰れていません。

![Pixelorama — 4358% zoom, 1 px grid](docs/assets/03_pixelorama_zoom.png)

**4358% 拡大のクローズアップ。** 頭・目・首の鱗・翼の爪が 1px のカリカリの格子で残り、鉛筆で1マスずつそのまま編集できます。

![GridLock の結果 — 天国シーン、448×252 インデックスドット絵](docs/assets/06_heaven_448x252.png)

**`448×252` の 1× Indexed PNG 結果** — 同じ ComfyUI ワークフローで出力した単色背景イラスト（`bg_remove=off`）を、すっきりしたドット絵スプライトにパレット整理したもの。

![パーツ分割 — 線で分割](docs/assets/0.7.6/02-parts-line-split.png)

![パーツ拡大](docs/assets/0.7.6/04-parts-zoom.png)

![3D プレビューパネル](docs/assets/0.7.6/05-3d-preview.png)

</details>

## クイックスタート

```bash
pip install -e ".[web,app]"   # スタジオ + ネイティブウィンドウ
gridlock app                  # ローカルデスクトップスタジオを起動
gridlock snap input.jpg -o output.png   # ゼロトークン CLI
```

### 単体デスクトップアプリ（Python不要）

ビルド済みバンドルは各 [GitHub Release](https://github.com/rt030627-rgb/gridlock-/releases) に添付されます。

| プラットフォーム | バンドル | 要件 |
| :--- | :--- | :--- |
| Windows 10 / 11 x64 | `GridLock-v*-windows-x64.zip` | WebView2 ランタイム（Windows 11 は標準搭載、Windows 10 は Microsoft からインストール） |
| macOS Apple Silicon | `GridLock-v*-macos-arm64.zip` | macOS 12+ |

**最新リリース（v0.7.6）は両方の zip を添付しています:** `GridLock-v0.7.6-windows-x64.zip`（検証済み）と `GridLock-v0.7.6-macos-arm64.zip`（ベストエフォートの CI ビルド、手動検証なし）。macOS arm64 ビルドはベストエフォートの CI ジョブで、`macos-15` ランナーが割り当てられない場合は macOS zip なしでリリースされます。

展開して `GridLock.exe`（Windows）または `GridLock.app`（macOS）を実行してください。

**Windows — 展開前にブロックを解除。** ダウンロードした zip には Mark-of-the-Web が付きます。ZIP のプロパティで **ブロックの解除** にチェック（または `Unblock-File`）してから展開してください。初回実行で「Windows により PC が保護されました」と出たら **詳細情報** → **実行**。展開後に Python.Runtime.dll がブロックされていた場合は PowerShell で
`Get-ChildItem -Path "<展開先フォルダ>" -Recurse | Unblock-File` を実行してください。
（署名されていないビルドです。）

**macOS — 初回起動。** ad-hoc 署名のみで公証（notarization）はありません（Gatekeeper）。
- **macOS 15（Sequoia）以降：** 一度起動するとブロックされます → *システム設定 › プライバシーとセキュリティ* → **このまま開く** → パスワードで確認。
- **macOS 14 以前：** アプリを右クリック → **開く** → **開く**。
- 上級者向け：`xattr -dr com.apple.quarantine /Applications/GridLock.app`。

**アップデート。** GridLock を終了し、アプリフォルダを新しいバンドルに置き換えてください（プロジェクトは `~/.gridlock` に残ります）。ソースから実行している場合はチェックアウトで `git pull`、依存が変わったら `pip install -e ".[web,app]"`。
**アンインストール。** アプリフォルダと `~/.gridlock`（プロジェクト・設定・ログ）を削除してください。

**その他のプラットフォーム。** Intel Mac・Linux：ソースから `pip install -e ".[web,app]"` の後に `gridlock app`。

### ブラウザデモ（インストール・サーバー不要）

同じスタジオが <https://rt030627-rgb.github.io/gridlock-/> で**ブラウザ内だけ**で動きます — GitHub Pages + Pyodide（Python・NumPy・Pillow を WebAssembly で）。画像はブラウザの外に出ず、サーバーもアップロードもありません。初回は約 25–40MB のランタイムを取得し（10–20 秒）、以後はブラウザキャッシュから読み込みます。ブラウザ WASM はネイティブより遅く、細かいピッチ（≤ 2.5px）の結果は時間がかかるか Web の時間制限に達することがあります。`gridlock batch` はデスクトップ専用です — 最高速度は単体アプリを。

### ComfyUI カスタムノード（手動インストール）

GridLock は ComfyUI ノード 2 つ — **GridLock Normalize**、**GridLock Save Assets** — をこのリポジトリ内の
カスタムノードフォルダとして同梱しています。**まだ ComfyUI Registry に未登録**のため ComfyUI
Manager での検索・自動インストールはできません。`custom_nodes` に git clone してインストールします:

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/rt030627-rgb/gridlock-.git gridlock-
```

ComfyUI を再起動すると **GridLock** カテゴリ（`GridLock Normalize`、`GridLock Save Assets`）が現れます。
必要なのは numpy と Pillow のみで、ComfyUI 環境に既に入っています。フォルダ名は `gridlock-` の
ままにしてください（`gridlock` に変えない）。

- **サンプルワークフロー:** [`examples/comfyui_gridlock_workflow.json`](examples/comfyui_gridlock_workflow.json) —
  LoadImage → GridLock Normalize → GridLock Save Assets（+ PreviewImage）。
  サンプルの LoadImage は ComfyUI のサンプル `example.png` を指すため、そのファイルがない環境もあります —
  **LoadImage** ノードで自分の画像を選びます（ファイル選択／アップロード）。
- **サンプルは既定のウィジェット値のまま**です（`mode=auto`、`pixelize_size=64`、`bg_model=corner`、整理トグルはオフ）—
  そのまま Queue しても下のドラゴンのようなきれいな結果は再現されません。下のドラゴンのような RGBA
  カットアウトなら **`mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`** にして
  **`remove_corner_watermark`、`remove_enclosed_holes`、`remove_shadows`** と
  **`remove_specks_max_px=24`** をオンにします（`alpha_cutoff` は `200` のまま）。アルファのない
  単色背景なら `bg_remove=off` と合う `bg_model` を使います。
- **mask の接続:** `LoadImage` の **MASK** 出力を `GridLock Normalize` の **mask** 入力につなぎます。
  ComfyUI は RGBA 画像のアルファを IMAGE テンソルではなく MASK として渡すため、この接続がないと
  アルファが失われ、半透明の影を切り落とせません。
- **`alpha_cutoff`**（既定 `200`、`0` = オフ）: `alpha < 200` のピクセルを Stage A の前に透明として扱い、
  RGBA カットアウトに焼き込まれた半透明の接地影を取り除きます。出力は 1× インデックス PNG
  （`mode=P`、`tRNS` index 0 — 1 ビット透過）です。
- 任意のクリーンアップトグルは既定オフ: `remove_corner_watermark`、`remove_enclosed_holes`、
  `remove_shadows`、`remove_specks_max_px`（`0` = オフ）。
- フォルダを外して ComfyUI を再起動すると、ワークフローに「ノードパックが不足 / 不明なパック」だけが
  表示されインストールボタンはありません — `custom_nodes` に再クローンすれば復旧します。
- **ノードの更新:** `cd ComfyUI/custom_nodes/gridlock- && git pull` の後に ComfyUI を再起動。
- ComfyUI なしでの確認: `python scripts/smoke_comfyui_node.py image.png --out out_dir`。

![ComfyUI ワークフロー — ドラゴンに GridLock Normalize、MASK 接続、alpha_cutoff 200](docs/assets/04_comfyui_workflow.png)

**ComfyUI — ドラゴンに適用したサンプルワークフロー。** `LoadImage.MASK → GridLock Normalize.mask` 接続、`mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`、整理トグルオン、`alpha_cutoff=200` → `448×252` インデックス出力。

![ComfyUI ワークフロー — 単色背景の天国シーン](docs/assets/05_comfyui_workflow_heaven.png)

**同じワークフローを単色背景のシーンに**（`bg_remove=off`）。

### MCP サーバー — AI エージェントから GridLock をツールとして呼ぶ

GridLock は **MCP（Model Context Protocol）** サーバーとしても動き、エージェント（Claude
Desktop、Cursor、Codex などの MCP クライアント）が GridLock をツールとして直接呼べます。
MCP SDK は任意インストール（extra）なので、コアの依存は numpy + Pillow のままです:

```bash
pip install -e ".[mcp]"
gridlock mcp          # stdio サーバー（stdin/stdout で JSON-RPC）
```

（ソースのチェックアウトからインストールします — GridLock は PyPI に公開しておらず、この extra はこのリポジトリの `pyproject.toml` にだけあります。）

MCP クライアントの設定（例: Claude Desktop の `claude_desktop_config.json`）に追加:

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

`gridlock` が PATH にない場合は `"command": "python", "args": ["-m", "gridlock.cli", "mcp"]`
（または venv の Python）を使ってください。ツールは **4 つ**です:

- **`convert`** — 画像 1 枚。`mode="snap"` はグリッド復元（`pitch="4"` や `grid="32x24"` で
  検出を省略）、`mode="pixelize"` は長辺 `size` ピクセルにリサンプル。
- **`batch`** — フォルダ 1 つ。`recursive`、`overwrite`、`palette_lock` / `palette_file`、
  `pitch_lock` / `pitch`、`scale`、`strict`、`report`。1 ファイルの失敗で残りは止まりません。
- **`sheet`** — シート ZIP（アトラス）。`inputs`（ファイル/フォルダ）、`scale`、
  `atlas_palette_mode`（`shared` / `per_frame` / `shared_order`）、`lock_grid`、`recursive`、`pid`。
- **`parts`** — パーツ提案 + 書き出し。`format="zip"`（パーツごとの 1× PNG + `palette.gpl` +
  `parts.json`）または `"aseprite"`（マルチレイヤー）、`pitch` / `grid`、`max_parts`、
  `min_part_px`、`target_parts`。

すべてのツールは CLI `--json` と同じ JSON 契約（下の「CLI 終了コード」参照）を返します:
`ok`、`command`、`exit_code`、`input`、`outputs`、`pitch`、`palette_count`、`warnings`、
`mixel_warning`、失敗時は `error: {code, message}` — 理由コードも終了コードも同じです。グリッドが
曖昧な場合やバッチの一部失敗は転送エラーではなく `ok: false, exit_code: 3` で返り（バッチは
`outcome: "partial_failure"` を追加）、extra なしで `gridlock mcp` を呼ぶと `E_MCP_MISSING` と
終了コード 2 でインストールコマンドを案内します。

### ダウンロードの検証

各リリースに `SHA256SUMS.txt` が添付されます。`sha256sum -c SHA256SUMS.txt`（Linux/macOS）または PowerShell で `Get-FileHash .\GridLock-*.zip -Algorithm SHA256` を実行して確認してください。

## 主な機能

### Stage A — 決定論的ピクセル正規化（0トークン）

- **A0 背景キー → A1 グリッド復元 → A2 セルサンプリング → A3 パレット → A4 トポロジー整理 → A5 セルアウト**、バイト単位で同一に再現できます。
- **A2 少数派フィーチャー · A3 重み付きマージ** — セル内の高コントラスト少数派（1×1 の目・ハイライト）を代表色として保持し、パレットのマージはクラスタの累積重みを使うため、小さいが実在する色が残ります。
- **Snap — 自動グリッド復元** — FFT サブビン放物線補間で小数ピッチ（例：1024/48 = 21.333）を見つけ、MDL セルペナルティ付きの整数境界 DP がグリッドを選び、高コントラストの orphan（1×1 の目・頬・ハイライト）は OKLab ΔE ガードで保持します。単色・チェッカーボード背景キーと 1px JPEG リンギング帯の除去により index 0 を透明にします。
- **Pixelize — 高解像度直行ルート** — 大きなイラストでは重い Snap 探索を完全にスキップします。長辺は `min(target_size, 元の長辺)`、短辺は元の縦横比を保ち（16:9 → 64×36、正方形に潰れません）、pitch ≥ 1.0 を保証します。1024px を超える画像で Snap 探索が 6 秒の予算を超えると、専用の案内とワンクリックの **Pixelize** 再試行ボタンが表示されます。
- **グリッド直接入力** — `gridlock snap --pitch K|KX,KY` または `--grid WxH`（スタジオの W×H / pitch 入力フォームを含む）で候補探索をスキップし、位相探索だけを実行します。グリッドが不確実なときは `ambiguous` バナーが表示されます。スタジオの `自動に戻す` は自動グリッドに戻し、入力欄を合わせます。
- **固定パレットマッチング** — `gridlock snap --palette-file P`（`pixelize`、`sheet`、MCP の `convert`/`sheet` ツールも同様）で `.gpl` / Lospec `.hex` / `.pal` パレットファイルの色だけに変換します。不透明ピクセルはすべてそのファイルの色になり、出力パレットもファイルと同一で、`--json` に `palette_source: "file"` と `palette` が入ります。ファイルが無い・空なら exit 2（`E_PALETTE_FILE`）。
- **セット全体でピッチを統一** — `gridlock sheet --pitch K[KX,KY]`（指定値）または `--pitch-lock`（最初のフレームのピッチ）で全フレームを同じピッチでサンプリングし、位相はフレームごとに別途探索します。`sheet.json` に `pitch_locked`・`pitch`・`pitch_source` が記録されます。`--lock-grid`（ピッチ＋位相）とは併用できません（exit 2 `E_BAD_SHEET_OPTION`）。
- **足のベースライン揃え** — `gridlock sheet --align-baseline` で全フレームの最下段の不透明行（足）を1本の接地ラインに揃えます。キャンバス高さを揃え、`sheet.json` に `baseline_aligned`・`baseline`・フレーム別 `baseline_shifts` が記録されます（`--json` にも）。
- **タイル継ぎ目チェック** — `gridlock seam tile.png ...`（ファイルまたはフォルダ）でタイルを巻き、左/右・上/下の端を比較します。端の組ごとに `compared`・`mismatch`・`mismatch_ratio`・`max_delta_e`・最大64件の `positions` と `seamless` を報告します。継ぎ目が無ければ exit 0、あれば exit 4（`EXIT_GATE`）。`--tol` で OKLab 色距離を許容、`--report` で JSON を保存。
- **エンジンメタデータ出力** — `gridlock sheet --engine godot` で Godot 4 の `SpriteFrames` リソース `sheet_frames.tres`（フレームごとに `AtlasTexture`、region はシート倍率に合わせる）を `sheet.png`・`sheet.json`・`palette.gpl` と一緒に ZIP へ入れます。`--engine-animation NAME`（既定 `default`）、`--engine-fps 5`、`--engine-no-loop`。`sheet.json` の meta に `engine` が入ります。
- **高密度グリッドの時間上限** — Snap のグリッドが 65,536 セル以上なら（ノイズ・周期パターンには終わりがない）Stage A に 30 秒の予算を置き、超えたら次の段階境界か k-means 反復で止めて理由を記録します。CLI `--json` の `E_SNAP_BUDGET` エラー（exit 7）に `budget: {reason, phase, budget_s, elapsed_s, grid}`、Studio は `E_DENSE_GRID_BUDGET` と同じ `budget` を返します。普通のグリッドはそのまま、これは最適化ではなく上限＋記録です。
- **3D 面マッピングプレビュー** (`gridlock view3d`, Studio → *3D プレビュー*) — 1× スプライトを立体（キューブ・ボックス・平面・八面体、Nearest サンプリング、UV は面ごとにスプライト全体）に貼って回転プレビューを表示し、`.obj` + `.mtl` + 1× `texture.png`（ZIP）または回転 GIF（既定 24 フレーム・12fps → 2 秒ループ・256×256）で書き出します。Studio 経路: `GET /api/projects/{pid}/frames/{fid}/view3d?shape=&yaw=&pitch=&size=`, `POST …/view3d/export?format=png|gif|obj`。
- **品質 lint**（決定論的な pass/fail、点数なし）— Stage A の結果ごとにレポートと `--json` に `quality_lint` を記録します（`checks`, `failed`, `pass`, `advisory`, `validation`）：孤立スペック、1×1 チェッカー、ディテール損失、トポロジー修正、枠端接触、パレット超過。人による評価セットで検証されるまでは**助言専用**です（`scripts/lint_validate.py`、ゲート: n ≥ 20、バランス正解率 ≥ 0.75、見逃し率 ≤ 0.20、`reports/lint_validation.json` に記録）— それまで自動判定には使わないでください。
- **保護マスク** — スタジオで保護したいセルを塗ると、トポロジー整理（clean_topology）がそのセルに手を触れません。
- **ゲーム用エクスポート** — Indexed PNG（`IHDR` カラータイプ 3 + `tRNS`、mode `P`、index 0 透明）、GIMP/Aseprite `.gpl`、Aseprite JSON、または3つをまとめた `.zip`。スタジオのエクスポートは 1× / 4× / 8× 拡大（NEAREST）に対応します（既定の 1× は Indexed PNG そのまま）。

### 背景 & 編集ツール

- **A0 HITL ヒント 4種** — コーナー透かし・二重背景・床の反射・閉じた背景の穴（輪郭の内側に閉じ込められた単色背景、前景の 0.2〜15%）を検出し、提案として表示します。自動削除はせず、適用・無視（フレームごとに記憶）・Undo を提供します。
- **背景を削除トグル** — `bg_remove: auto | off` をフレームごとに保存しキャッシュキーに含めます。`off` なら画像全体を不透明のまま維持します。
- **背景消しゴム（マジックワンド）** — クリック位置の 4 連結領域（OKLab ΔE ≤ 0.08）を同じ Undo スタックに消し込みます。Undo 1 回で復元。
- **結果ドットをクリック → パレットのスワッチをハイライト** — 保護マスク・背景消しゴムがオフのとき、After 側のドットを純粋なクリック（移動 ≤ 4px）するとその 1× ピクセルを即座に読み、対応スワッチを強調します（`alpha=0` は `#0`）。パレット下に `選択: #7 · #8A2B1F` を表示します。

### Stage B — マルチフレームシート

- **マルチフレームフィルムストリップ** — 画像を2枚以上ドロップするとフィルムストリップが表示され、`+ フレーム追加` で追加、切り替え・削除・並べ替えができます。フレームごとにグリッド・パレット・undo/redo・手動グリッド・モード・保護マスクが独立です。
- **パレットロック（全フレーム）** — 現在のパレットを全フレームに一括（全部か無しか）で適用し、進捗とキャンセルを提供します。
- **Aseprite 互換 `Sheet ZIP`** — `sheet.png` + `sheet.json`（フレーム座標が 1×/4×/8× の倍率に合わせて拡大）+ `palette.gpl`。
- **アトラスパレットモード** — `shared`（既定）は全フレームを 1 つのパレットに固定、`per_frame` はフレームごとに自分の色を保持します（255 色以下ならインデックス、超えたら RGBA）。`palettes/NNN_*.gpl` を書き出し、スタジオ・API/Web ブリッジ・`gridlock sheet --atlas-palette-mode per_frame` から使えます。

![Sheet ZIP の per_frame アトラスパレットモード — 天国・料理・武器・ドラゴン](docs/assets/07_sheet_per_frame.png)

**`per_frame` パレットの Sheet ZIP** — 天国・料理・武器・ドラゴンの 4 フレームが 1 枚のシートでそれぞれの色を保ちます。

### パーツ分割 (ベータ) — 1 枚のスプライトを名前付きレイヤーへ

- **パーツ分割パネル**（右パネル → `パーツ分割 (ベータ)`、既定は折りたたみ）— 1× スプライトからパーツを提案し、境界を直してから書き出します。元のスプライトは変更されません。
- **パーツ提案** — スケール適応 watershed 提案（目標パーツ数 / 最大パーツ / 最小 px）、`初期化`で再提案、`元に戻す`/`やり直し` 40 段階。
- **線で分割 · 境界ブラシ · 新パーツ** — パーツに線を引いて分割（引いた線のセル自体が切断線、開いた端はパーツ内の最短経路で境界まで）、境界のピクセルを別パーツへ移動、新パーツ作成。
- **選択を結合 · 選択を削除 · 非表示 · 名前変更** — チェックしたパーツを結合・削除（削除したパーツのピクセルは最も長い境界を接する隣のパーツへ吸収、最後の 1 個は削除不可、元に戻す可）、目のアイコンで 1 個だけ非表示、名前をクリックして改名。削除した番号は再利用せず、提案・初期化のときだけ 1 から数え直します。
- **書き出し** — `.aseprite`（パーツごとに 1 レイヤー、UTF-8 レイヤー名）と **パーツ ZIP**（パーツごとの 1× Indexed PNG + `palette.gpl` + `parts.json`）。すべての編集がパーティション不変（すべての不透明ピクセルがちょうど 1 パーツに属す）を保ちます。

### 便利な機能

- **スタジオ4言語（EN / KO / JA / ZH）** — ヘッダーの言語セレクターで即時（リロードなし）に切り替わり保存されます。初回は `navigator.language` で自動判定します。
- **クリップボード往復** — `Ctrl+C` は結果 PNG（Indexed、選択した倍率）をコピーし、`Ctrl+V` は画像をスタジオに貼り付けます（マルチフレームシートではフレーム追加）。
- **`gridlock batch` CLI** — フォルダ一括処理：1枚ずつストリーミング、`--recursive` で相対サブパスを保持、既存の出力は既定でスキップ（`--overwrite` で上書き）、`--palette-lock` / `--palette-file`、`--pitch-lock` / `--pitch K[KX,KY]`（フォルダ全体でピッチを統一：最初の成功フレームまたは指定値）、`--scale 1|4|8`。1ファイルが失敗しても残りを続け、失敗理由（`error_code`、`error_message`）を記録し、JSON レポートを書きます。`--json` には `outcome`（`ok` / `ambiguous` / `partial_failure` / `failed`）、`summary`、ファイル別の `files` リストが加わります。
- **ローカル専用デスクトップスタジオ** — `127.0.0.1` でのみ公開される3ペインのバニラ JS スタジオ。使い捨て `#token` フラグメントのセッション交換、`If-Match` リビジョン、Origin 許可リスト。
- **コピーレフト依存ゼロ** — コア依存は Pillow・numpy のみ（MIT/BSD/Apache のみ）。`check_licenses.py` が全依存クロージャを監査します。

## ゲームツール連携ガイド

- **Aseprite** — `1×` Indexed PNG を `File → Open` で開き、`Palette → Load Palette` で `.gpl` を読み込みます。スプライトシートは `Sheet ZIP`（`sheet.png` + `sheet.json` + `palette.gpl`）を Aseprite シートとしてインポートします。

![Aseprite でドラゴンの 1× Indexed PNG とパレットを開いた画面](docs/assets/08_aseprite_dragon.png)

**ドラゴンの書き出しをそのまま開いた Aseprite** — 左のパレットがスプライトの色と一致します。
- **Pixelorama（無料・オープンソース）** — `1×` PNG と `.gpl` をウィンドウにドラッグ＆ドロップ。シートは `Spritesheet (new project)` で `sheet.png` を読み込みます。
- **Godot / Unity** — `1×` Indexed PNG を Nearest フィルター（Point・ミップマップなし）でインポートし、`sheet.json` のフレーム矩形でアニメーションを組みます。

## トラブルシューティング

<details>
<summary>Windows — 初回起動でアプリがブロックされる</summary>

ダウンロードした zip には Mark-of-the-Web が付きます。ZIP のプロパティで **ブロックの解除** をチェック（または `Unblock-File .\GridLock-v*.zip`）してから展開してください。初回実行で「Windows により PC が保護されました」と出たら **詳細情報** → **実行**。展開後に `Python.Runtime.dll` がブロックされていたら PowerShell で `Get-ChildItem -Path "<展開先フォルダ>" -Recurse | Unblock-File` を実行してください。
</details>

<details>
<summary>macOS — Gatekeeper がアプリを開けない</summary>

ad-hoc 署名のみで公証（notarization）はありません。macOS 15（Sequoia）以降：一度起動を試みる → *システム設定 › プライバシーとセキュリティ* → **このまま開く** → パスワードで確認。macOS 14 以前：アプリを右クリック → **開く** → **開く**。または `xattr -dr com.apple.quarantine /Applications/GridLock.app`。
</details>

<details>
<summary>高解像度画像が Pixelize で開いた — Snap に切り替えるには</summary>

長辺が 1024px を超える画像は高速な Pixelize 経路で開きます。バナーの **Snap で再試行** を押すとグリッド探索全体（6 秒予算）を実行します。手動の `W×H`・pitch 入力でも可。
</details>

<details>
<summary>エクスポート名が崩れる・韓国語ファイル名の問題</summary>

v0.5.7 からダウンロードヘッダは RFC 5987（`filename` ASCII フォールバック + UTF-8 `filename*`）、ZIP メンバーには UTF-8 フラグ（0x800）を付けるため、Windows でも韓国語・CJK ファイル名がそのまま往復します。それでも崩れる場合は Issue でお知らせください。
</details>

## ベンチマーク

| 指標 | 結果 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 16 カテゴリ平均) | **88.3%**（0.8828、≥ 80% で合格） |
| 16MP ピークメモリ | **137.5 MB**（< 150 MB、VmHWM 増分 78 MB） |
| 16MP 処理時間 | **12.9 s** |
| phase_preview p95 | **29.43 ms**（予算 50 ms） |
| Stage A 1024px | **942.2 ms**（予算 2000 ms） |
| ゴールデンダイジェスト | **168 cases (0 diff)** |
| テスト | ローカル **753 passed・4 skipped**（Playwright と任意の MCP extra を含む。ない方は skip）— `python3 -m pytest tests -q` |
| 依存ライセンス監査 | **0 copyleft** |
| パッケージアプリのスモークテスト | `--smoke-test`（静的 → セッション交換 → Stage A → PNG エクスポート） |

残る弱点（評価セットのチューニングなしで記録）：bicubic 25.0%、scale_odd 37.5%、bilinear 62.5%。ノイズ2種（gaussian_noise 87.5%、salt_pepper 100%）は v0.2.5 の A0 条件付き 3×3 メディアンで改善しました。

**既知の制限 (v0.7.6):**

- macOS arm64 バンドルは CI のみでビルド（`macos-15` ランナー、`continue-on-error`）され、手動検証はしていません。検証済みプラットフォームは Windows x64 です。**v0.7.6 には macOS arm64 zip が含まれています**（CI ビルド、手動検証なし）。
- ComfyUI カスタムノードは手動 `git clone` インストールで、ComfyUI Registry に申請済みですが**まだ Active ではありません**（審査待ち）— まだ ComfyUI Manager からはインストールできません。
- MCP サーバーは任意 extra（`pip install -e ".[mcp]"`）が必要です — GridLock は PyPI に公開されていません（PyPI の `gridlock` は別パッケージ）。
- サンプルワークフローは既定のウィジェット値で配布されています（注意: ComfyUI のサンプル画像を指し、既定値はカットアウト向けではありません）。RGBA カットアウトなら `mode=snap`、`manual_pitch=3.0`、`bg_model=gradient`、クリーンアップのトグルをオン、`alpha_cutoff=200` にして `LoadImage.MASK → GridLockNormalize.mask` を配線してください。

## CLI の終了コード

すべてのサブコマンド（`snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app`）が
`--json` を受け付けます：stdout に JSON オブジェクト 1 つ（`ok`、`command`、`exit_code`、`input`、
`outputs`、`pitch`、`palette_count`、`warnings`、`mixel_warning`、失敗時は `error`）を出します。
終了コードは失敗の*理由*を表します：

| コード | 意味 |
| :--- | :--- |
| `0` | 成功 |
| `1` | `serve` / `app` 専用：アプリウィンドウまたはローカルサーバーが起動できず（`mcp`：サーバー起動失敗） |
| `2` | 引数・オプションの誤り（`E_BAD_GRID_OVERRIDE`、`E_INPUT_FORMAT`、`E_INPUT_NOT_DIR`、`E_BAD_SCALE` …） |
| `3` | グリッドが曖昧（`snap`）／バッチに失敗・曖昧なフレームあり（バッチの `--json` は `outcome` で `ok`・`ambiguous`・`partial_failure`・`failed` を区別） |
| `4` | ゲート検査の失敗 — `seam` がタイルの継ぎ目を検出（`EXIT_GATE`） |
| `5` | 予期しない内部エラー（`E_INTERNAL`） |
| `6` | 入力ファイル・フォルダが無い（`E_INPUT_NOT_FOUND`） |
| `7` | 変換失敗（`E_SNAP_BUDGET`、Stage A エラー） |
| `8` | 出力ファイルを書けない（`E_OUTPUT_WRITE`） |

## 構成

| モジュール | 役割 |
| :--- | :--- |
| `gridlock/preprocess.py` | A0: ヘッダ上限、アルファ/チェッカー/単色背景判定、ブレンドリング除去 |
| `gridlock/grid_recover.py` | A1: プロファイル、収縮正規化、FFT + 自己相関 + ラン長候補、整数境界 DP + MDL λ_cell、ペア評価 |
| `gridlock/sampler.py` | A2: 面積加重サンプリング、アルファヒステリシス、リーダクラスタリング、加重中央値 |
| `gridlock/palette.py` | A3: K-Means++、完全連結マージ、OKLCH ランプ、プリセットパーサ、ベイヤーディザ |
| `gridlock/topology.py` | A4 整理（orphan・double-pixel・stray）、A5 セルアウト |
| `gridlock/pipeline.py` | Stage A オーケストレーション、Pixelize 縦横比維持のサイズ計算、診断レポート（`GLSD1` ダイジェスト） |
| `gridlock/stage_b.py` | Mode A-Sheet、ゲート8種、伸長補正、パッカー、Aseprite JSON |
| `gridlock/server/` | FastAPI ローカルスタジオ：アップロード、ライブプレビュー、エクスポート、セキュリティ（許可リスト・`#token` 交換・If-Match・Origin）、ネイティブ保存ブリッジ（`bridge.py`）、パッケージスモークテスト（`smoke.py`） |
| `gridlock/server/static/` | スタジオシェル（`index.html`, `styles.css`）、`js/app.js`、`js/i18n.js`（EN/KO/JA/ZH 辞書） |
| `packaging/` | デスクトップアプリのエントリポイント、PyInstaller スペック、アイコン生成器、リリース制約ファイル |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app` / `mcp`、`--json`、終了コード 0/1/2/3/4/5/6/7/8 |
| `gridlock/mcp_server.py` | MCP サーバー（任意 extra `.[mcp]`）: ツール 4 つ `convert` / `batch` / `sheet` / `parts`、`--json` と同じ JSON 契約 |
| `gridlock/mcp_tools.py` | SDK なしでも呼べる MCP ツール本体: CLI `--json` 経路の実行 + `parts` 提案/書き出し（zip · aseprite） |
| `gridlock/parts_export.py` | Parts ZIP / `.aseprite` の共通ビルダー（スタジオと MCP が同じバイトを生成） |
| `gridlock/batch.py` | フォルダ一括：相対パス保持、skip/overwrite、パレットロック、ピッチロック（`--pitch-lock` / `--pitch`）、ファイル別エラー分離と理由コード |
| `gridlock/server/sheet.py` | マルチフレームシート：フレームインデックス、原子的パレットロックジョブ、倍率同期シート ZIP |
| `scripts/eval_real.py` | Gate A3 観測ハーネス（`split=real`、観測専用） |
| `gridlock/filename_safety.py` | ファイル名安全化：Windows 予約デバイス名・末尾の点/空白・パス要素の除去 |
| `gridlock/server/progress.py` | % ローディングオーバーレイ用の Stage A ステップ別進捗（インメモリ） |
| `gridlock/server/frames.py` | フレーム別状態（グリッド・パレット・マスク・params・A0 キャッシュ） |
| `gridlock/server/compute.py` | 協調的キャンセルのジョブレジストリ（進捗・キャンセル・コミットロック） |
| `gridlock/server/cache.py` | フレーム別ステージキャッシュキー（`source_hash` + `mask_version`） |
| `gridlock/cancel.py` | キャンセル信号・1024px 高解像度 Snap の時間予算 |

## 開発

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

実装中に判明したスペック補正は [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md) に記録しています（A-01 … A-19）。

### デスクトップアプリのビルド

```bash
pip install -e ".[web,app]" pyinstaller
python packaging/make_icons.py
pyinstaller packaging/gridlock.spec --noconfirm
dist/GridLock/GridLock --smoke-test smoke.json    # ヘッドレス確認
```

`v*` タグをプッシュすると `.github/workflows/release.yml` がバージョン単一ソース検査 → テスト → ライセンス監査 → Windows/macOS ビルド → ビルド済みアプリのスモークテスト → zip と `SHA256SUMS.txt` を添付した GitHub Release を実行します。macOS arm64 zip は GitHub の `macos-15`（Apple Silicon）ランナーでベストエフォートでビルドします。

## ロードマップとサポート

- **v0.7.6 — パッチ: パーツ `.aseprite` 書き出し · エラー原因の表示 · Web デモシェルの同期** — デスクトップの保存ブリッジが `.aseprite` を許可するよう修正（拡張子の許可リストに漏れていて *Export .aseprite* が `E_EXT` で失敗）、パーツ書き出しのトーストに実際の原因を表示し、ブリッジが `~/.gridlock/logs/app.log` に記録します。GitHub Pages シェル（`gridlock/web/index.html`）も 0.7.5 の Studio UI（1 行ヒント、面別テクスチャ、3D 拡大表示）と同期しました。テスト 751 → 753。パッケージ版 `0.7.6`。
- **v0.7.5 — セット一貫性 · 3D プレビュー · 品質リント · 高密度グリッド予算と候補の遅延計算 · UI 文言・i18n 整理** — 固定パレットマッチング（`--palette-file`）、セット全体で 1 つのピッチ（`sheet --pitch` / `--pitch-lock`）、足元ベースライン揃え（`--align-baseline`）、タイル継ぎ目検査（`gridlock seam`）、Godot `.tres` メタデータ書き出し（`sheet --engine godot`）、3D プレビュー（`gridlock view3d`、Studio の 3D プレビューと面別テクスチャ、OBJ/GIF 書き出し）、決定論的 `quality_lint`（助言用 — 検証待ち）、高密度グリッドの 20 秒上限と理由記録、候補の遅延計算（クリックで計算・キャッシュ・失敗再試行）、4 言語の UI 文言・i18n 整理（1 行ヒント + ツールチップ詳細、ローカライズされたファイル選択）。テスト 632 → 751。パッケージ版 `0.7.5`。
- **v0.7.0 — CLI 自動化（JSON + 終了コード）· フォルダ一括 · MCP サーバー** — すべての CLI コマンドが `--json` を受け付け（1 オブジェクト: `ok`、`command`、`exit_code`、`input`、`outputs`、`pitch`、`palette_count`、`warnings`、`mixel_warning`、`error{code,message}`）、理由別の終了コードで終わります（0 成功、2 入力エラー、3 グリッド曖昧・バッチ部分失敗、6 ファイルなし、7 変換失敗、8 出力書き込み失敗）。`gridlock batch` はフォルダを変換し（任意 `--recursive`）、1 ファイルが失敗しても続けて失敗ごとに `error_code` / `error_message` を記録、フォルダ全体のピッチを固定する `--pitch-lock` / `--pitch`（`--palette-lock` の隣）と `--json` の `outcome`（`ok` / `ambiguous` / `partial_failure` / `failed`）·`summary`·`files` を追加しました。任意インストールの **MCP サーバー**（`gridlock mcp`、extra `.[mcp]`）はツール 4 つ — `convert`、`batch`、`sheet`、`parts` — を同じ JSON 契約で公開します。レガシー整理、`mixel_warning_failed` を黙って飲み込まず記録、tautology テスト修正。テスト 584 → 632。パッケージ版 `0.7.0`。
- **v0.6.5 — パーツ分割(ベータ) · mixel 診断 · シート `lock_grid` · `shared_order` パレットモード · 折りたたみパネル** — 1× スプライトからパーツ提案、線で分割（線のセルが切断線、端は最短経路）、境界ブラシ、結合 / 削除（ピクセルは最長境界の隣へ吸収、元に戻す可）/ 非表示 / 名前変更、.aseprite + パーツ ZIP 書き出し。削除した番号は再利用しない。`mixel_warning` は 2 色が混じったセルを表示（診断専用、golden 0 diff、Pixelize ではオフ）、`--lock-grid` はシート全フレームをフレーム 0 のグリッドでサンプリング、`shared_order` はフレーム 0 のパレット枠を固定して新しい色を末尾に追加、右パネルは折りたたみ式。テスト 437 → 584。パッケージ版 `0.6.5`。
- **v0.5.9 — MotW ダイアログのロケール対応 · ブラウザデモ（GitHub Pages + Pyodide）** — Windows の `Python.Runtime.dll` Mark-of-the-Web 起動エラーダイアログが OS の UI ロケールに従います（既定は英語、`ko` のときのみ韓国語）。ゼロサーバーの Web デモが同じスタジオを Pyodide（314.0.8 固定、Python 3.14 + NumPy + Pillow WASM）でブラウザ内で動かします：同じ API のインメモリ `WebBridge`（アップロード、Snap/Pixelize、A0 HITL、消しゴム、マスク、パレット、フレーム + Sheet ZIP、パレットロック、PNG/.gpl/ZIP 書き出し、4 言語）、初回ロードの ~25–40MB ダウンロードとローカル処理のみの案内、Web モードのバナーと細ピッチのトースト（デスクトップ Releases へのリンク）、SharedArrayBuffer なしで単一 Web Worker に `postMessage`、`scripts/build_web.py` と GitHub Pages ワークフロー。コア：wasm32 numpy 向けに `topology.py` のラン長を `np.intp` へキャスト（ゴールデン 168 件 0 diff）。テスト 301 → 314。
- **v0.5.8 — 結果ドットのクリックでパレットのスワッチをハイライト** — `保護マスク`・`背景消しゴム` がオフのとき、Split（右側の After）／After／Grid ビューの結果ドットを **4px 以下の純粋なクリック**で押すと、オフスクリーンキャンバスからその 1× ピクセルを即座にサンプリングし（サーバー往復なし）、`alpha=0` なら `#0`（透明）、それ以外は RGB が一致するパレットのインデックス（なければ最短距離）のスワッチに `.picked` の枠を付け、パレット下に `選択: #7 · #8A2B1F` のように表示する。ドラッグ・パン・分割ハンドル・Before 側のクリックは無視し、`Esc`・新規アップロード・フレーム切替・パレットの Undo/Redo で解除される。i18n 4 言語 165 キー。
- **v0.5.7 — CJK ファイル名 · 背景除去トグル · 背景消しゴム · 囲われた穴のヒント** — ダウンロードヘッダを RFC 5987（ASCII `filename` フォールバック＋ UTF-8 `filename*`）に統一し、エクスポート名は元ファイルの語幹を使用。ZIP は UTF-8 フラグ(0x800)を明示し、CLI・バッチの stdout を UTF-8(`errors="replace"`)に再設定して Windows cp949 コンソールでもクラッシュしない。`背景を削除` トグル(`bg_remove: auto | off`)はフレームごとに保存されキャッシュキーに含まれ、off なら全体を不透明のまま維持。`背景消しゴム`（マジックワンド、`POST /frames/{fid}/a0-wand`）はクリックした元座標から ΔE ≤ 0.08 の 4 連結領域を消し、同じ Undo スタックに積む（1 回の Undo で復元）。A0 HITL 4 番目の提案 `enclosed_bg_holes`（輪郭の内側に閉じ込められた単色背景の穴、前景の 0.2%〜15%）は検出のみで、適用・無視・Undo を備える。i18n 4 言語 163 キー。
- **v0.5.6 — 極限速度最適化 · 高解像度の自動 Pixelize** — 出力を1ビットも変えずに Stage A のボトルネックを除去：A0 単色背景のフラッドフィルを角ごとの OKLab 通過判定＋スパン塗りに(1344×756: 11.0 秒 → 0.22 秒)、A4 同色成分を行ラン＋ベクトル化 union-find に、ダブルピクセル試行をインプレースに(448×252: 19.4 秒 → 1.9 秒)、A3 k-means 距離をドット積に(1e-9 の同点は正確式で再確認)、A2 リーダークラスタリングは平坦なソート配列に、Pixelize モードは A1 グリッド探索なしで `pixelize_dims` からグリッドを作る。ゴールデン 168 件 0 diff(semantic digest 不変)、Gate A1 8/8、Gate A2 grid_exact 0.8828・aligned 0.8109 維持。高解像度 Snap アップロード(長辺 > 1024px)は即座に Pixelize で開き現在のスライダー値(既定 64)を使い、4 言語バナー(「高解像度のため Pixelize で素早く開きました」)に **Snap で再試行**(従来の 6 秒予算経路)と閉じるを用意。≤1024px は従来どおり。進捗率は次のステップへ緩やかに進み、止まったように見えない。
- **v0.5.5 — A3 重み修正 · A2 少数特徴 · A0 HITL ヒント** — `complete_linkage_merge` に各クラスターの実際の累積重みを渡すよう修正し、`build_ramp` は観測セル色が割り当てられるパレット枠のみを残す(ゴールデン 168 件の色数 1077 → 941)。A2 は宣言のみだった `minority_ratio` / `minority_delta_e`(仕様 §5.2)を実装し、セル内の高コントラスト少数特徴を代表色として保持する。A0 は透かし・二重背景・床反射の3種を検出のみで HITL ヒントとして表示(自動削除なし)。Studio で適用/無視とフレーム単位の Undo を提供し、無視した種類はフレームごとに記憶する。Gate A1 8/8、Gate A2 grid_exact 平均 0.8828(aligned 0.7395 → 0.8109)、ゴールデン 168 中 54 件変動(corrupt のみ、原画 0 diff、平均 aligned 0.8015 → 0.8559、最大 −0.016)。
- **v0.5.0 — A1 グリッド検出 ablation** — Step 1: `term2` 0/0 ガード(単色前景は中立値 0.5) + coarse 標本 32 → 64 行; Step 4: `term4` 複雑度ペナルティ `T4_SCALE = 0.9`(calibration 2 件回復、逆進 0)。Step 2(coarse top3 → top5)・Step 3(非整数候補ゲート)は calibration 実測後 rollback(改善 0; 36% コスト / 1 件損失)。Gate A1 clean_nearest 100%、Gate A2 grid_exact 平均 0.8828(0.875→)、ゴールデン 168 中 2 件変動(誤答→正答 1、誤答→誤答 1)、残り 0 diff。
- **v0.4.5 — Pixelize 縦横比 · 高解像度トースト統一 · スタジオ i18n** — Pixelize が元の縦横比を維持（長辺 = 目標、短辺は比例。16:9 → 64×36、正方形入力はビット同一）/ `E_HIGH_RES_SNAP` が初回アップロードと `+ フレーム追加` の **両方** で同じ専用トースト + ワンクリック Pixelize ボタンを表示（トーストは常に最前面）/ スタジオ EN · KO · JA · ZH — ヘッダー言語セレクター（即時反映・保存・自動判定）、`t(key, params)` プレースホルダー、139キー4言語パリティテスト / 4言語 README。
- **v0.4.2 — プレビュー高速化 · UX 修正** — `E_HIGH_RES_SNAP` 専用案内 + ワンクリック Pixelize 再試行（保持した `File` は再試行・トースト閉じ・新アップロードで解放）/ 追加・切り替えたフレームに候補カード3枚・`bg`・時間を表示 / `自動に戻す` がグリッド入力欄を自動結果に同期 / フレーム別 A0 + A1 ステージキャッシュ（`source_hash` + `mask_version` キー）/ 新しいプレビューは同じフレームの進行中プレビューのみ先取りキャンセル / A4 トポロジーベクトル化（256px スプライト 1460 → ~295ms、ゴールデン 168件 0 diff）。
- **v0.4.1 — ホットフィックス：フレーム分離 · キャンセル** — preview/palette/mask/export が要求した `frame_id` のフレーム状態を読み書き（フレーム別状態・undo/redo スタック・手動グリッド・モード）/ `+ フレーム追加` とフィルムストリップへのドロップは常に追加、`ファイルを開く` は新しいプロジェクト / 協調的キャンセル（`threading.Event`、`POST /jobs/{id}/cancel`、A0〜A4 と A1 探索ループ内で確認、コミットロック内で再確認）/ Snap 高解像度（`max(w,h)>1024`）A1 時間予算 6秒 — 1024 以下の経路は 1ビットも変わらない / Pixelize サイズスライダー最大値 `min(256, 元の長辺)`、Pixelize でグリッド適用時は Snap に自動切り替え。
- **v0.4.0 — 実機バグ6件修正** — フィルムストリップのフレーム切替でキャンバス・候補・元画像を交換（シーケンスガード）/ 最前面の `%` ステップ別ローディングオーバーレイ・キャンセル / Pixelize 直行アップロード（`mode=pixelize`、Snap A1 を省略）・1024 超の案内 / Pixelize `target_size > 元のサイズ` をクランプ / 手動 W×H↔pitch 切替時に現在値を自動入力・小数入力 / Ctrl+V オーバーレイ即時表示・マルチフレーム追加、Ctrl+C で結果 PNG をクリップボードへ。
- **v0.3.5 — 総点検 · ハードニング** — 入力境界（CLI `--pitch/--grid`、スタジオ手動グリッド）/ `batch` が自分の出力を再探索しない・シンボリックリンク安全・Windows 予約語・大文字小文字衝突 `~2` / サーバー同時ロックジョブ `409`・コミット直前キャンセル再確認・フレーム ID 検証・`scale` 厳格検証・ZIP 64MB 上限 / スタジオ UI ロック中の編集ロック・削除後のフィルムストリップ復帰・バナー更新 / ステージング・fd・RSS ストレステスト再検証。
- **完了：** M0 ベースライン · M1 Stage A（Gate A1 100%、Gate A2 87.5%）· M2 ローカルサーバーセキュリティ + パフォーマンス予算 · M3 Stage B + エクスポーター · Desktop Studio (A-17) · v0.1.5 スタジオ安定化 · v0.2.0 単体 `.exe` / `.app` パッケージング + 自動リリースパイプライン (A-19) · v0.2.5 A1/A0 ベクトル化・条件付きノイズ除去・スタジオストレステスト · v0.3.0 グリッド直接入力、フォルダ一括 CLI、マルチフレームシートスタジオ + 原子的パレットロック、Gate A3 観測ハーネス · v0.3.5 総点検ハードニング · v0.4.0 実機バグ6件修正 · v0.4.1 フレーム分離 + 協調的キャンセル · v0.4.2 プレビューキャッシュ · 先取りキャンセル · A4 加速 · v0.4.5 Pixelize 縦横比 · 高解像度トースト統一 · スタジオ i18n · v0.5.0 A1 グリッド検出 ablation · v0.5.5 A3 クラスター重みマージ · A2 少数特徴の保持 · A0 HITL 背景ヒント · v0.5.6 ビット同一の高速化 · 高解像度自動 Pixelize · v0.5.7 CJK ファイル名 · 背景除去トグル · 背景消しゴム · 囲われた穴のヒント · v0.5.8 ドットクリックでパレットハイライト · v0.5.9 MotW ロケールダイアログ · ブラウザデモ.
- **不採用（v0.3.0 Stretch）：** 2次微分境界補助信号 — `bilinear` は 0.5→0.75 に上がったが `bicubic` が 0.375→0.25 に下がったため「他カテゴリの低下なし」の規則により却下（キャリブレーション専用の実験）。
- **v0.6.0 — ComfyUI カスタムノード · Sheet ZIP アトラスパレットモード · ビット同一の高速化** — 手動インストールの ComfyUI ノード（`GridLock Normalize`、`GridLock Save Assets`；`alpha_cutoff=200` 既定、サンプルワークフローに `LoadImage.MASK → mask` を配線）、Sheet ZIP の `shared` / `per_frame` アトラスパレットモード + `gridlock sheet` CLI、ビット同一の 1.9×–4.2× デスクトップ / 2.1×–2.6× WASM 高速化。パッケージ版 `0.6.0`。

全マイルストーン（v0.1.0 → v0.7.6）：[`CHANGELOG.md`](CHANGELOG.md)。

*気になったら Star か sponsor を押してください。*
