# GridLock

[English](README.md) | **한국어** | [日本語](README.ja.md) | [简体中文](README.zh-CN.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Latest Release](https://img.shields.io/github/v/release/rt030627-rgb/gridlock-?label=release)](https://github.com/rt030627-rgb/gridlock-/releases/latest)
[![Try in Browser](https://img.shields.io/badge/Try%20in%20Browser-Web%20Demo-2ea44f.svg)](https://rt030627-rgb.github.io/gridlock-/)
[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![Zero Copyleft](https://img.shields.io/badge/dependencies-0%20copyleft-brightgreen.svg)](#벤치마크)
[![4 Languages](https://img.shields.io/badge/i18n-EN%20%7C%20KO%20%7C%20JA%20%7C%20ZH-blue.svg)](#주요-기능)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

> **AI 이미지를 Aseprite·Pixelorama에 넣기 전에 바로 편집할 수 있는 진짜 도트(1× Indexed PNG · `.gpl` 팔레트 · 스프라이트 시트)로 바꿔줍니다 — 100% 로컬, 0-token.**

![GridLock Studio — 레드 드래곤 Snap 후보](docs/assets/0.7.6/01-snap-candidates.png)

**GridLock Studio 0.7.6 — 레드 드래곤 Snap 후보.** `449×253` pitch 3.00 후보가 *Best*로 뽑혔고, 결과는 16색 1× 스프라이트(투명 72%, 4,199 ms)입니다.

### ▶ [브라우저에서 바로 써보기 — 설치 없는 웹 데모](https://rt030627-rgb.github.io/gridlock-/)

**→ https://rt030627-rgb.github.io/gridlock-** · Pyodide로 100% 클라이언트 실행(이미지는 브라우저 밖으로 나가지 않음) · 첫 로드에 ~25–40MB 다운로드 · 크거나 촘촘한 스프라이트는 네이티브 데스크톱 앱이 더 빠릅니다.

### ⬇ [다운로드 — GitHub Releases](https://github.com/rt030627-rgb/gridlock-/releases)

**검증된 플랫폼은 Windows x64입니다.** 최신 릴리스 **v0.7.6**은 Windows x64 zip과 macOS arm64 zip을 함께 올렸습니다(CI 빌드, 수동 검증 아님).

### 파츠 분리 · Aseprite 레이어 · 3D 미리보기 (0.7.6)

![파츠 분리 — 제안 경계 강조](docs/assets/0.7.6/03-parts-proposal.png)

**파츠 분할(Beta).** *파츠 제안*으로 1× 스프라이트를 파츠로 나눕니다(여기선 Part 1 29,276 px · Part 2 2,202 px) — 브러시나 *선으로 분리*로 경계를 고친 뒤 내보냅니다.

![Aseprite — 내보낸 .aseprite의 레이어 6개](docs/assets/0.7.6/12-aseprite-layers.png)

**Aseprite 1.3.18.7로 연 `.aseprite`** — 파츠마다 레이어 하나(Part 1–6), 이 화면에선 Part 4가 숨김 상태입니다.

![Aseprite 레이어 토글](docs/assets/0.7.6/13-aseprite-layers.gif)

**Aseprite에서 파츠 레이어를 껐다 켜는 모습.**

![3D 미리보기 — 큐브 회전](docs/assets/0.7.6/11-3d-cube-rotation.gif)

**3D 미리보기.** 1× 스프라이트를 큐브에 얹은 모습(512, yaw 93°, pitch −9°) — 회전 GIF·OBJ ZIP·PNG 미리보기로 내보냅니다. *크게 보기*는 더 큰 창으로 엽니다.

![3D 미리보기 — 크게 보기](docs/assets/0.7.6/06-3d-large.png)

![GridLock 데스크톱 앱 0.7.6](docs/assets/0.7.6/09-desktop-app.png)

**GridLock 데스크톱 앱(Windows x64) — 0.7.6 UI.**

![GridLock 웹 데모 0.7.6 UI](docs/assets/0.7.6/10-web-demo.png)

**웹 데모(GitHub Pages)도 같은 0.7.6 UI입니다.**

<details>
<summary>스크린샷 더 보기</summary>

![Pixelorama — 1× Indexed PNG opened](docs/assets/02_pixelorama_full.png)

**Pixelorama에 바로 불러온 화면.** 투명 체크보드 위 `672×378`의 `1×` Indexed PNG — 1× 그대로 열려 픽셀이 하나도 뭉개지지 않습니다.

![Pixelorama — 4358% zoom, 1 px grid](docs/assets/03_pixelorama_zoom.png)

**4358%로 확대한 클로즈업.** 머리·눈·목 비늘·날개 발톱이 1px 칼격자로 살아 있어, 연필로 한 칸씩 바로 편집할 수 있습니다.

![GridLock 결과 — 천국 장면, 448×252 인덱스 도트](docs/assets/06_heaven_448x252.png)

**`448×252` 1× Indexed PNG 결과** — 같은 ComfyUI 워크플로로 뽑은 단색 배경 일러스트(`bg_remove=off`)를 깔끔한 도트 스프라이트로 팔레트 정리한 결과입니다.

![파츠 분리 — 선 분리](docs/assets/0.7.6/02-parts-line-split.png)

![파츠 확대](docs/assets/0.7.6/04-parts-zoom.png)

![3D 미리보기 패널](docs/assets/0.7.6/05-3d-preview.png)

</details>

## 빠른 시작

```bash
pip install -e ".[web,app]"   # 스튜디오 + 네이티브 창
gridlock app                  # 로컬 데스크톱 스튜디오 실행
gridlock snap input.jpg -o output.png   # 0토큰 CLI
```

### 단독 데스크톱 앱 (Python 불필요)

빌드된 번들은 각 [GitHub Release](https://github.com/rt030627-rgb/gridlock-/releases)에 첨부됩니다.

| 플랫폼 | 번들 | 요구 사항 |
| :--- | :--- | :--- |
| Windows 10 / 11 x64 | `GridLock-v*-windows-x64.zip` | WebView2 런타임 (Windows 11 기본 포함, Windows 10은 Microsoft에서 설치) |
| macOS Apple Silicon | `GridLock-v*-macos-arm64.zip` | macOS 12+ |

**최신 릴리스(v0.7.6)는 두 zip을 모두 올렸습니다:** `GridLock-v0.7.6-windows-x64.zip`(검증)과 `GridLock-v0.7.6-macos-arm64.zip`(best-effort CI 빌드, 수동 검증 아님). macOS arm64 빌드는 best-effort CI 잡이라 `macos-15` 러너가 배정되지 않으면 macOS zip 없이 릴리스됩니다.

압축을 풀고 `GridLock.exe`(Windows) 또는 `GridLock.app`(macOS)을 실행하세요.

**Windows — 압축 해제 전 차단 해제.** 다운로드한 zip에는 Mark-of-the-Web이 붙습니다. ZIP 파일의 속성에서 **차단 해제**를 체크(또는 `Unblock-File`)한 뒤 압축을 푸세요. 첫 실행 때 "Windows에서 PC를 보호했습니다"가 뜨면 **추가 정보** → **실행**. 압축을 푼 뒤 Python.Runtime.dll이 차단됐다면 PowerShell에서
`Get-ChildItem -Path "<압축 해제 폴더>" -Recurse | Unblock-File`을 실행하세요.
(서명되지 않은 빌드입니다.)

**macOS — 첫 실행.** ad-hoc 서명만 되어 있어 공증(notarization)은 없습니다(Gatekeeper).
- **macOS 15(Sequoia) 이상:** 한 번 실행을 시도하면 차단됨 → *시스템 설정 › 개인정보 보호 및 보안* → **그래도 열기** → 암호 확인.
- **macOS 14 이하:** 앱 우클릭 → **열기** → **열기**.
- 고급 사용자용: `xattr -dr com.apple.quarantine /Applications/GridLock.app`.

**업데이트.** GridLock을 종료하고 앱 폴더를 새 번들로 교체하세요(프로젝트는 `~/.gridlock`에 남습니다). 소스에서 실행 중이면 체크아웃에서 `git pull` 후 의존성이 바뀐 경우 `pip install -e ".[web,app]"`.
**삭제.** 앱 폴더와 `~/.gridlock`(프로젝트·설정·로그)을 지우세요.

**그 밖의 플랫폼.** Intel Mac·Linux: 소스에서 `pip install -e ".[web,app]"` 후 `gridlock app`.

### 브라우저 데모 (설치·서버 불필요)

같은 스튜디오가 <https://rt030627-rgb.github.io/gridlock-/> 에서 **브라우저 안에서만** 돕니다 — GitHub Pages + Pyodide(Python·NumPy·Pillow를 WebAssembly로). 이미지는 브라우저 밖으로 나가지 않으며 서버도 업로드도 없습니다. 첫 방문에 ~25–40MB 런타임을 내려받고(10–20초), 이후엔 브라우저 캐시에서 불러옵니다. 브라우저 WASM은 네이티브보다 느려서 미세 피치(≤ 2.5px) 결과는 오래 걸리거나 웹 시간 제한에 걸릴 수 있고 `gridlock batch`는 데스크톱 전용입니다 — 전체 속도는 단독 앱을 쓰세요.

### ComfyUI 커스텀 노드 (수동 설치)

GridLock은 ComfyUI 노드 두 개 — **GridLock Normalize**, **GridLock Save Assets** — 를 이 저장소 안의
커스텀 노드 폴더로 함께 배포합니다. **아직 ComfyUI Registry에 등록되지 않아** ComfyUI Manager
검색·자동 설치가 되지 않으므로, `custom_nodes`에 git clone으로 설치하세요:

```bash
cd ComfyUI/custom_nodes
git clone https://github.com/rt030627-rgb/gridlock-.git gridlock-
```

ComfyUI를 재시작하면 **GridLock** 카테고리(`GridLock Normalize`, `GridLock Save Assets`)가 보입니다.
필요한 것은 numpy와 Pillow뿐이며 ComfyUI 환경에 이미 들어 있습니다. 폴더 이름은 `gridlock-`
그대로 두세요(`gridlock`으로 바꾸지 마세요).

- **예제 워크플로:** [`examples/comfyui_gridlock_workflow.json`](examples/comfyui_gridlock_workflow.json) —
  LoadImage → GridLock Normalize → GridLock Save Assets (+ PreviewImage).
  예제의 LoadImage는 ComfyUI 기본 샘플 `example.png`를 가리키므로, 그 파일이 없는 환경도 있습니다 —
  **LoadImage** 노드에서 자기 이미지를 선택(파일 선택/업로드)하세요.
- **예제는 기본 위젯 값 그대로**입니다(`mode=auto`, `pixelize_size=64`, `bg_model=corner`, 정리 토글 꺼짐) —
  그대로 Queue하면 아래 드래곤 같은 깨끗한 결과가 재현되지 않습니다. 아래 드래곤처럼 RGBA 컷아웃이면
  **`mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`** 로 두고 **`remove_corner_watermark`,
  `remove_enclosed_holes`, `remove_shadows`** 와 **`remove_specks_max_px=24`** 를 켜세요(`alpha_cutoff`는
  `200` 그대로). 알파 없는 단색 배경이면 `bg_remove=off`와 맞는 `bg_model`을 쓰면 됩니다.
- **mask 연결:** `LoadImage`의 **MASK** 출력을 `GridLock Normalize`의 **mask** 입력에 연결하세요.
  ComfyUI는 RGBA 이미지의 알파를 IMAGE 텐서가 아니라 MASK로 넘기므로, 이 연결이 없으면 알파가
  사라져 반투명 그림자를 자를 수 없습니다.
- **`alpha_cutoff`** (기본 `200`, `0` = 끄기): `alpha < 200`인 픽셀을 Stage A 전에 투명으로
  처리해, RGBA 컷아웃에 구워진 반투명 바닥 그림자를 지웁니다. 출력은 1× Indexed PNG
  (`mode=P`, `tRNS` index 0 — 1비트 투명)입니다.
- 선택 정리 토글은 기본 꺼짐: `remove_corner_watermark`, `remove_enclosed_holes`,
  `remove_shadows`, `remove_specks_max_px` (`0` = 끄기).
- 폴더를 빼고 ComfyUI를 재시작하면 워크플로에 "누락된 노드 팩 / 알 수 없는 팩"만 뜨고 설치
  버튼은 없습니다 — `custom_nodes`에 다시 clone하면 복구됩니다.
- **노드 업데이트:** `cd ComfyUI/custom_nodes/gridlock- && git pull` 후 ComfyUI 재시작.
- ComfyUI 없이 확인: `python scripts/smoke_comfyui_node.py image.png --out out_dir`.

![ComfyUI 워크플로 — 드래곤에 GridLock Normalize, MASK 연결, alpha_cutoff 200](docs/assets/04_comfyui_workflow.png)

**ComfyUI — 드래곤에 적용한 예제 워크플로.** `LoadImage.MASK → GridLock Normalize.mask` 연결, `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, 정리 토글 켜짐, `alpha_cutoff=200` → `448×252` 인덱스 출력.

![ComfyUI 워크플로 — 단색 배경의 천국 장면](docs/assets/05_comfyui_workflow_heaven.png)

**같은 워크플로를 단색 배경 장면에** (`bg_remove=off`).

### MCP 서버 — AI 에이전트가 GridLock을 도구로 직접 호출

GridLock은 **MCP(Model Context Protocol)** 서버로도 돌아, 에이전트(Claude Desktop, Cursor,
Codex 등 MCP 클라이언트)가 GridLock을 도구로 직접 부릅니다. MCP SDK는 선택 설치(extra)라
코어 의존성은 numpy + Pillow 그대로입니다:

```bash
pip install -e ".[mcp]"
gridlock mcp          # stdio 서버 (stdin/stdout으로 JSON-RPC)
```

(소스 체크아웃에서 설치하는 방식이에요 — GridLock은 PyPI에 올라가 있지 않고, 이 extra는 이 저장소 `pyproject.toml`에만 있습니다.)

MCP 클라이언트 설정(예: Claude Desktop `claude_desktop_config.json`)에 추가:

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

`gridlock`이 PATH에 없으면 `"command": "python", "args": ["-m", "gridlock.cli", "mcp"]`
(또는 venv의 Python 경로)를 쓰세요. 도구는 **4개**입니다:

- **`convert`** — 이미지 하나. `mode="snap"`은 격자 복원(`pitch="4"` 또는 `grid="32x24"`로
  탐지 생략), `mode="pixelize"`는 긴 변 `size`픽셀로 리샘플.
- **`batch`** — 폴더 하나. `recursive`, `overwrite`, `palette_lock` / `palette_file`,
  `pitch_lock` / `pitch`, `scale`, `strict`, `report`. 파일 하나가 실패해도 나머지를 계속합니다.
- **`sheet`** — 시트 ZIP(atlas). `inputs`(파일/폴더), `scale`, `atlas_palette_mode`
  (`shared` / `per_frame` / `shared_order`), `lock_grid`, `recursive`, `pid`.
- **`parts`** — 파츠 제안 + 내보내기. `format="zip"`(파츠별 1× PNG + `palette.gpl` +
  `parts.json`) 또는 `"aseprite"`(멀티 레이어), `pitch` / `grid`, `max_parts`, `min_part_px`,
  `target_parts`.

모든 도구는 CLI `--json`과 같은 JSON 계약을 돌려줍니다(아래 "CLI 종료 코드" 참고): `ok`,
`command`, `exit_code`, `input`, `outputs`, `pitch`, `palette_count`, `warnings`,
`mixel_warning`, 실패 시 `error: {code, message}` — 이유 코드와 종료 코드도 같습니다. 격자가
불확실하거나 배치가 부분 실패하면 전송 오류가 아니라 `ok: false, exit_code: 3`으로 돌아오고
(배치는 `outcome: "partial_failure"` 추가), extra 없이 `gridlock mcp`를 부르면 `E_MCP_MISSING`과
함께 종료 코드 2로 설치 명령을 알려 줍니다.

### 다운로드 검증

각 릴리스에 `SHA256SUMS.txt`가 첨부됩니다. `sha256sum -c SHA256SUMS.txt`(Linux/macOS) 또는 PowerShell에서 `Get-FileHash .\GridLock-*.zip -Algorithm SHA256`으로 확인하세요.

## 주요 기능

### Stage A — 결정론적 픽셀 정규화 (0토큰)

- **A0 배경 키 → A1 격자 복원 → A2 셀 샘플링 → A3 팔레트 → A4 위상 정리 → A5 셀아웃**, 바이트 단위로 동일하게 재현됩니다.
- **A2 소수 피처 · A3 가중치 병합** — 셀 안 고대비 소수(1×1 눈·하이라이트)를 대표색으로 보존하고, 팔레트 병합은 클러스터의 누적 가중치를 써서 작지만 실제인 색이 살아남습니다.
- **Snap — 자동 격자 복원** — FFT 서브빈 포물선 보간으로 분수 피치(예: 1024/48 = 21.333)를 찾고, MDL 셀 페널티가 붙은 정수 경계 DP가 격자를 고르며, 고대비 orphan(1×1 눈동자·볼터치·하이라이트)은 OKLab ΔE 가드로 보존합니다. 단색·체커보드 배경 키와 1px JPEG 링잉 띠 제거로 index 0을 투명으로 만듭니다.
- **Pixelize — 고해상도 직행 경로** — 큰 일러스트에서는 무거운 Snap 탐색을 완전히 건너뜁니다. 장변을 `min(target_size, 원본 장변)`으로 맞추고 단변은 원본 종횡비를 지키며(16:9 → 64×36, 정사각형으로 찌그러지지 않음), pitch ≥ 1.0을 보장합니다. 1024px 초과 이미지에서 Snap 탐색이 6초 예산을 넘기면 전용 안내와 원클릭 **Pixelize** 재시도 버튼이 뜹니다.
- **격자 직접 입력** — `gridlock snap --pitch K|KX,KY` 또는 `--grid WxH`(스튜디오의 W×H / pitch 입력 폼 포함)로 후보 탐색을 건너뛰고 위상 탐색만 실행합니다. 격자가 불확실하면 `ambiguous` 배너가 뜹니다. 스튜디오 `자동 복귀`는 자동 격자로 돌아가며 입력칸을 맞춥니다.
- **고정 팔레트 매칭** — `gridlock snap --palette-file P`(`pixelize`, `sheet`, MCP `convert`/`sheet` 도구도 동일)로 `.gpl` / Lospec `.hex` / `.pal` 팔레트 파일의 색으로만 변환합니다. 불투명 픽셀은 모두 그 파일의 색이고 출력 팔레트도 파일과 같으며, `--json`에 `palette_source: "file"`과 `palette`가 실립니다. 파일이 없거나 비어 있으면 exit 2(`E_PALETTE_FILE`).
- **세트 전체 pitch 통일** — `gridlock sheet --pitch K[KX,KY]`(직접 지정) 또는 `--pitch-lock`(첫 프레임의 pitch)으로 모든 프레임을 같은 pitch로 샘플링하고 위상은 프레임마다 따로 탐색합니다. `sheet.json`에 `pitch_locked`·`pitch`·`pitch_source`가 기록됩니다. `--lock-grid`(pitch+phase)와는 함께 쓸 수 없습니다(exit 2 `E_BAD_SHEET_OPTION`).
- **발 기준선 정렬** — `gridlock sheet --align-baseline`로 모든 프레임의 가장 아래 불투명 줄(발)을 하나의 지면 선에 맞춥니다. 캔버스 높이를 맞추고 `sheet.json`에 `baseline_aligned`·`baseline`·프레임별 `baseline_shifts`가 기록됩니다(`--json`에도).
- **타일 이음새 검사** — `gridlock seam tile.png ...`(파일 또는 폴더)로 타일을 감아 좌/우, 위/아래 가장자리를 비교합니다. 가장자리 쌍마다 `compared`·`mismatch`·`mismatch_ratio`·`max_delta_e`·최대 64개 `positions`와 `seamless`를 보고합니다. 이음새가 없으면 exit 0, 있으면 exit 4(`EXIT_GATE`), `--tol`로 OKLab 색 거리 허용, `--report`로 JSON 저장.
- **엔진 메타데이터 내보내기** — `gridlock sheet --engine godot`로 Godot 4 `SpriteFrames` 리소스 `sheet_frames.tres`(프레임마다 `AtlasTexture`, region은 시트 배율에 맞춤)를 `sheet.png`·`sheet.json`·`palette.gpl` 옆에 함께 넣습니다. `--engine-animation NAME`(기본 `default`), `--engine-fps 5`, `--engine-no-loop`. `sheet.json` meta에 `engine`이 기록됩니다.
- **빽빽한 격자 시간 상한** — Snap 격자가 65,536칸 이상이면(노이즈·주기 패턴은 끝나는 지점이 없음) Stage A에 30초 예산을 걸고, 넘으면 다음 단계 경계나 k-means 반복에서 멈춰 이유를 남깁니다: CLI `--json`의 `E_SNAP_BUDGET` 오류(exit 7)에 `budget: {reason, phase, budget_s, elapsed_s, grid}`, Studio는 `E_DENSE_GRID_BUDGET`과 같은 `budget` 객체. 보통 격자는 그대로이고, 이건 최적화가 아니라 상한+기록입니다.
- **3D 면 매핑 미리보기** (`gridlock view3d`, Studio → *3D 미리보기*) — 1× 스프라이트를 도형(큐브·박스·평면·옥타, Nearest 샘플링, UV는 면마다 스프라이트 전체)에 얹어 회전 미리보기를 띄우고 `.obj` + `.mtl` + 1× `texture.png`(ZIP) 또는 회전 GIF(기본 24프레임·12fps → 2초 루프·256×256)로 내보냅니다. Studio 경로: `GET /api/projects/{pid}/frames/{fid}/view3d?shape=&yaw=&pitch=&size=`, `POST …/view3d/export?format=png|gif|obj`.
- **품질 검사(lint)** (결정론 pass/fail, 점수 없음) — Stage A 결과마다 리포트와 `--json`에 `quality_lint`가 기록됩니다(`checks`, `failed`, `pass`, `advisory`, `validation`): 고립 점(speck), 1×1 체커보드, 디테일 소실, 토폴로지 수정 빈도, 테두리 닿음, 팔레트 초과. 사람 평가셋으로 검증되기 전에는 **advisory 전용**입니다(`scripts/lint_validate.py`, 게이트: n ≥ 20, 균형 정확도 ≥ 0.75, 놓친 실패율 ≤ 0.20, `reports/lint_validation.json`에 기록) — 그 전에는 자동 판정에 쓰지 마세요.
- **보호 마스크** — 스튜디오에서 보호할 셀을 칠하면 위상 정리(clean_topology)가 그 셀을 건드리지 않습니다.
- **게임용 내보내기** — Indexed PNG(`IHDR` 컬러 타입 3 + `tRNS`, mode `P`, index 0 투명), GIMP/Aseprite `.gpl`, Aseprite JSON, 또는 셋을 묶은 `.zip`. 스튜디오 내보내기는 1× / 4× / 8× 확대(NEAREST)를 지원합니다(기본 1×는 Indexed PNG 그대로).

### 배경 & 편집 도구

- **A0 HITL 제안 4종** — 코너 워터마크, 이중 배경, 바닥 반사, 닫힌 배경 구멍(윤곽선 안에 갇힌 단색 배경, 전경의 0.2~15%)을 감지해 제안만 띄웁니다. 자동 삭제는 없고 적용/무시(프레임별 기억)/Undo를 제공합니다.
- **배경 제거 토글** — `bg_remove: auto | off`를 프레임별로 저장하고 캐시 키에 포함합니다. `off`면 이미지 전체를 불투명으로 유지합니다.
- **배경 지우개(매직 완드)** — 클릭한 지점 기준 4-연결 영역(OKLab ΔE ≤ 0.08)을 같은 Undo 스택에 지우고, Undo 1회로 원복합니다.
- **결과 도트 클릭 → 팔레트 스와치 하이라이트** — 보호 마스크·배경 지우개가 꺼진 상태에서 After 쪽 도트를 순수 클릭(이동 ≤ 4px)하면 그 1× 픽셀을 즉시 읽어 해당 스와치를 강조하고(`alpha=0`은 `#0`), 팔레트 아래에 `선택: #7 · #8A2B1F`를 표시합니다.

### Stage B — 멀티 프레임 시트

- **멀티 프레임 필름스트립** — 이미지 2장 이상을 드롭하면 필름스트립이 뜨고, `+ 프레임 추가`로 append, 전환·삭제·순서 변경을 합니다. 프레임마다 격자·팔레트·undo/redo·수동 격자·모드·보호 마스크가 독립입니다.
- **팔레트 락 (전 프레임)** — 현재 팔레트를 모든 프레임에 한 번에(전부 아니면 전무) 적용하며 진행률과 취소를 제공합니다.
- **Aseprite 호환 `Sheet ZIP`** — `sheet.png` + `sheet.json`(프레임 좌표가 1×/4×/8× 배율과 함께 확대) + `palette.gpl`.
- **아틀라스 팔레트 모드** — `shared`(기본)는 모든 프레임을 한 팔레트로 고정하고, `per_frame`은 프레임마다 자기 색을 유지합니다(255색 이하면 인덱스, 넘으면 RGBA), `palettes/NNN_*.gpl`을 쓰며 Studio·API/웹 브리지·`gridlock sheet --atlas-palette-mode per_frame`에서 쓸 수 있습니다.

![Sheet ZIP per_frame 아틀라스 팔레트 모드 — 천국·음식·무기·드래곤](docs/assets/07_sheet_per_frame.png)

**`per_frame` 팔레트의 Sheet ZIP** — 천국·음식·무기·드래곤 4프레임이 한 시트에서 각자 색을 유지합니다.

### 파츠 분할 (베타) — 스프라이트 하나를 이름 붙은 레이어로

- **파츠 분할 패널** (오른쪽 패널 → `파츠 분할 (베타)`, 기본은 접힘) — 1× 스프라이트에서 파츠를 제안받고 경계를 고친 뒤 내보냅니다. 원본 스프라이트는 바뀌지 않습니다.
- **파츠 제안** — 스케일 적응형 watershed 제안(목표 파츠 수 / 최대 파츠 / 최소 픽셀), `초기화`로 다시 제안, `실행 취소`/`다시 실행` 40단계.
- **선으로 분리 · 경계 브러시 · 새 파츠** — 파츠 위에 선을 그어 나누고(그은 선의 셀 자체가 절단선, 열린 끝은 파츠 안 최단 경로로 경계까지), 경계 픽셀을 다른 파츠로 옮기거나 새 파츠를 만듭니다.
- **선택 병합 · 선택 삭제 · 숨기기 · 이름 바꾸기** — 체크한 파츠를 병합하거나 삭제(삭제한 파츠의 픽셀은 가장 긴 국경을 맞댄 이웃 파츠로 흡수, 마지막 1개는 삭제 불가, 실행 취소 가능), 눈 아이콘으로 한 파츠만 숨기기, 이름을 눌러 이름 바꾸기. 지운 번호는 다시 쓰지 않고, 제안·초기화 때만 1부터 다시 셉니다.
- **내보내기** — `.aseprite`(파츠마다 레이어 하나, UTF-8 레이어 이름)와 **파츠 ZIP**(파츠별 1× Indexed PNG + `palette.gpl` + `parts.json`). 모든 편집이 파티션 불변(모든 불투명 픽셀이 정확히 한 파츠에 속함)을 유지합니다.

### 편의 기능

- **스튜디오 4개 국어 (EN / KO / JA / ZH)** — 헤더의 언어 선택기로 즉시(새로고침 없이) 바뀌고 저장되며, 첫 방문에는 `navigator.language`로 자동 감지합니다.
- **클립보드 왕복** — `Ctrl+C`는 결과 PNG(Indexed, 선택한 배율)를 복사하고, `Ctrl+V`는 이미지를 스튜디오로 붙여넣습니다(다중 프레임 시트에서는 프레임 추가).
- **`gridlock batch` CLI** — 폴더 배치: 한 장씩 스트리밍, `--recursive`로 상대 하위 경로 보존, 기존 출력은 기본 건너뜀(`--overwrite` 시 덮어쓰기), `--palette-lock` / `--palette-file`, `--pitch-lock` / `--pitch K[KX,KY]`(폴더 전체의 피치 통일: 첫 성공 프레임 또는 지정값), `--scale 1|4|8`. 파일 하나가 실패해도 나머지를 계속하고 실패 이유(`error_code`, `error_message`)를 남기며 JSON 리포트를 씁니다. `--json`에는 `outcome`(`ok` / `ambiguous` / `partial_failure` / `failed`), `summary`, 파일별 `files` 목록이 추가됩니다.
- **로컬 전용 데스크톱 스튜디오** — `127.0.0.1`에만 열리는 3단 바닐라 JS 스튜디오. 일회용 `#token` 프래그먼트를 세션 쿠키로 교환, `If-Match` 리비전, Origin 허용목록.
- **카피레프트 의존성 0개** — 코어 의존성은 Pillow·numpy뿐(MIT/BSD/Apache만), `check_licenses.py`가 전체 의존성 클로저를 감사합니다.

## 게임 툴 연동 가이드

- **Aseprite** — `1×` Indexed PNG를 `File → Open`으로 열고, `Palette → Load Palette`로 `.gpl`을 불러옵니다. 스프라이트 시트는 `Sheet ZIP`(`sheet.png` + `sheet.json` + `palette.gpl`)을 Aseprite 시트로 가져옵니다.

![Aseprite에서 드래곤 1× Indexed PNG와 팔레트를 연 화면](docs/assets/08_aseprite_dragon.png)

**드래곤 내보내기를 바로 연 Aseprite** — 왼쪽 팔레트가 스프라이트 색과 맞습니다.
- **Pixelorama (무료 오픈소스)** — `1×` PNG와 `.gpl`을 창에 드래그 앤 드롭하세요. 시트는 `Spritesheet (new project)`로 `sheet.png`를 불러옵니다.
- **Godot / Unity** — `1×` Indexed PNG를 Nearest 필터(Point, 밉맵 끄기)로 임포트하고, `sheet.json`의 프레임 좌표로 애니메이션을 구성합니다.

## 트러블슈팅

<details>
<summary>Windows — 첫 실행에서 앱이 차단될 때</summary>

다운로드한 zip에는 Mark-of-the-Web이 붙습니다. ZIP 파일 속성에서 **차단 해제**를 체크(또는 `Unblock-File .\GridLock-v*.zip`)한 뒤 압축을 푸세요. 첫 실행 때 "Windows에서 PC를 보호했습니다"가 뜨면 **추가 정보** → **실행**. 압축을 푼 뒤 `Python.Runtime.dll`이 차단됐다면 PowerShell에서 `Get-ChildItem -Path "<압축 해제 폴더>" -Recurse | Unblock-File`을 실행하세요.
</details>

<details>
<summary>macOS — Gatekeeper가 앱을 열지 못할 때</summary>

ad-hoc 서명만 된 빌드라 공증(notarization)이 없습니다. macOS 15(Sequoia) 이상: 한 번 실행 시도 → *시스템 설정 › 개인정보 보호 및 보안* → **그래도 열기** → 암호 확인. macOS 14 이하: 앱 우클릭 → **열기** → **열기**. 또는 `xattr -dr com.apple.quarantine /Applications/GridLock.app`.
</details>

<details>
<summary>고해상도 이미지가 Pixelize로 열렸을 때 Snap으로 강제하려면</summary>

장변이 1024px을 넘는 이미지는 빠른 Pixelize 경로로 열립니다. 배너의 **Snap으로 재시도**를 누르면 전체 격자 탐색(6초 예산)을 돌리고, 수동 `W×H`·pitch를 입력해도 됩니다.
</details>

<details>
<summary>내보낸 파일 이름이 깨지거나 한국어 파일명이 문제일 때</summary>

v0.5.7부터 다운로드 헤더가 RFC 5987(`filename` ASCII 폴백 + UTF-8 `filename*`)이고 ZIP 멤버에 UTF-8 플래그(0x800)를 붙여 Windows에서도 한국어/CJK 파일명이 그대로 왕복합니다. 그래도 깨지면 이슈로 알려 주세요.
</details>

## 벤치마크

| 지표 | 결과 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 손상 16개 카테고리 평균) | **88.3%** (0.8828) · aligned **81.1%** (0.8109) |
| 16MP 피크 메모리 | **137.5 MB** (< 150 MB, VmHWM 증분 78 MB) |
| 16MP 처리 시간 | **12.9 s** |
| phase_preview p95 | **29.43 ms** (예산 50 ms) |
| Stage A 1024px | **942.2 ms** (예산 2000 ms) |
| 골든 다이제스트 | **168 cases (0 diff)** |
| 테스트 | 로컬 **753 passed · 4 skipped** (Playwright + 선택 설치 MCP extra 포함; 둘 중 없는 쪽은 skip) — `python3 -m pytest tests -q` |
| 의존성 라이선스 감사 | **0 copyleft** |
| 패키지 앱 스모크 테스트 | `--smoke-test` (정적 → 세션 교환 → Stage A → PNG 내보내기) |

남은 약점(평가 세트 튜닝 없이 기록): bicubic 25.0%, scale_odd 37.5%, bilinear 62.5%. 노이즈 2종(gaussian_noise 87.5%, salt_pepper 100%)은 v0.2.5의 A0 조건부 3×3 메디안으로 개선됐습니다.

**알려진 한계 (v0.7.6):**

- macOS arm64 번들은 CI에서만 빌드(`macos-15` 러너, `continue-on-error`)되고 수동 검증하지 않았습니다. 검증된 플랫폼은 Windows x64입니다. **v0.7.6에는 macOS arm64 zip이 포함됐습니다**(CI 빌드, 수동 검증 아님).
- ComfyUI 커스텀 노드는 수동 `git clone` 설치이고 ComfyUI Registry에 제출했지만 **아직 Active가 아닙니다**(심사 대기) — 아직 ComfyUI Manager로 설치할 수 없습니다.
- MCP 서버는 선택 설치(`pip install -e ".[mcp]"`)가 필요합니다 — GridLock은 PyPI에 게시돼 있지 않습니다(PyPI의 `gridlock`은 다른 패키지).
- 예제 워크플로는 기본 위젯 값으로 배포되며(함정: ComfyUI 샘플 이미지를 가리키고 기본값은 컷아웃에 맞지 않습니다) RGBA 컷아웃이라면 `mode=snap`, `manual_pitch=3.0`, `bg_model=gradient`, 정리 토글 켜기, `alpha_cutoff=200`으로 두고 `LoadImage.MASK → GridLockNormalize.mask`를 연결하세요.

## CLI 종료 코드

모든 하위 명령(`snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app`)이 `--json`을
받습니다: stdout에 JSON 객체 하나(`ok`, `command`, `exit_code`, `input`, `outputs`, `pitch`,
`palette_count`, `warnings`, `mixel_warning`, 실패 시 `error`)를 내보냅니다. 종료 코드는
실패한 *이유*를 말합니다:

| 코드 | 뜻 |
| :--- | :--- |
| `0` | 성공 |
| `1` | `serve` / `app` 전용: 앱 창 또는 로컬 서버가 뜨지 못함 (`mcp`: 서버 시작 실패) |
| `2` | 인자·옵션 오류 (`E_BAD_GRID_OVERRIDE`, `E_INPUT_FORMAT`, `E_INPUT_NOT_DIR`, `E_BAD_SCALE` …) |
| `3` | 격자가 불확실함(`snap`) / 배치에 실패·불확실 프레임 있음 (배치 `--json`은 `outcome`으로 `ok`·`ambiguous`·`partial_failure`·`failed`를 구분) |
| `4` | 게이트 검사 실패 — `seam`이 타일 이음새를 찾음 (`EXIT_GATE`) |
| `5` | 예상치 못한 내부 오류 (`E_INTERNAL`) |
| `6` | 입력 파일·폴더가 없음 (`E_INPUT_NOT_FOUND`) |
| `7` | 변환 실패 (`E_SNAP_BUDGET`, Stage A 오류) |
| `8` | 출력 파일을 쓸 수 없음 (`E_OUTPUT_WRITE`) |

## 구조

| 모듈 | 역할 |
| :--- | :--- |
| `gridlock/preprocess.py` | A0: 헤더 상한, 알파/체커/단색 배경 판정, 블렌드 링 제거 |
| `gridlock/grid_recover.py` | A1: 프로파일, 수축 정규화, FFT + 자기상관 + 런길이 후보, 정수경계 DP + MDL λ_cell, 쌍 평가 |
| `gridlock/sampler.py` | A2: 면적 가중 샘플링, 알파 히스테리시스, 리더 클러스터링, 가중 중앙값 |
| `gridlock/palette.py` | A3: K-Means++, 완전연결 병합, OKLCH 램프, 프리셋 파서, 베이어 디더 |
| `gridlock/topology.py` | A4 정리(orphan·double-pixel·stray), A5 셀아웃 |
| `gridlock/pipeline.py` | Stage A 오케스트레이션, Pixelize 종횡비 유지 크기 계산, 진단 리포트(`GLSD1` 다이제스트) |
| `gridlock/stage_b.py` | Mode A-Sheet, 게이트 8종, 신장 보정, 패커, Aseprite JSON |
| `gridlock/server/` | FastAPI 로컬 스튜디오: 업로드, 라이브 프리뷰, 내보내기, 보안(허용목록·`#token` 교환·If-Match·Origin), 네이티브 저장 브리지(`bridge.py`), 패키지 스모크 테스트(`smoke.py`) |
| `gridlock/server/static/` | 스튜디오 셸(`index.html`, `styles.css`), `js/app.js`, `js/i18n.js` (EN/KO/JA/ZH 사전) |
| `packaging/` | 데스크톱 앱 진입점, PyInstaller 스펙, 아이콘 생성기, 릴리스 제약 파일 |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `sheet` / `seam` / `serve` / `app` / `mcp`, `--json`, 종료 코드 0/1/2/3/4/5/6/7/8 |
| `gridlock/mcp_server.py` | MCP 서버(선택 extra `.[mcp]`): 도구 4개 `convert` / `batch` / `sheet` / `parts`, `--json`과 같은 JSON 계약 |
| `gridlock/mcp_tools.py` | SDK 없이도 부를 수 있는 MCP 도구 본체: CLI `--json` 경로 실행 + `parts` 제안/내보내기(zip · aseprite) |
| `gridlock/parts_export.py` | Parts ZIP / `.aseprite` 공용 빌더(스튜디오와 MCP가 같은 바이트를 만듦) |
| `gridlock/batch.py` | 폴더 배치: 상대 경로 보존, skip/overwrite, 팔레트 락, 피치 락(`--pitch-lock` / `--pitch`), 파일별 오류 격리와 이유 코드 |
| `gridlock/server/sheet.py` | 다중 프레임 시트: 프레임 인덱스, 원자적 팔레트 락 잡, 배율 동기화 시트 ZIP |
| `scripts/eval_real.py` | Gate A3 관측 하네스 (`split=real`, 관측 전용) |
| `gridlock/filename_safety.py` | 파일명 안전 정제: Windows 예약 장치명·끝 점/공백·경로 성분 제거 |
| `gridlock/server/progress.py` | Stage A 단계별 진행률(% 오버레이용, 인메모리) |
| `gridlock/server/frames.py` | 프레임별 상태(격자·팔레트·마스크·params·A0 캐시) |
| `gridlock/server/compute.py` | 협력적 취소 잡 레지스트리(진행률·취소·커밋 락) |
| `gridlock/server/cache.py` | 프레임별 단계 캐시 키(`source_hash` + `mask_version`) |
| `gridlock/cancel.py` | 취소 신호·1024px 고해상도 Snap 시간 예산 |

## 개발

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

구현 중 발견한 스펙 보정은 [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md)에 기록합니다(A-01 … A-19).

### 데스크톱 앱 빌드

```bash
pip install -e ".[web,app]" pyinstaller
python packaging/make_icons.py
pyinstaller packaging/gridlock.spec --noconfirm
dist/GridLock/GridLock --smoke-test smoke.json    # 헤드리스 확인
```

`v*` 태그를 푸시하면 `.github/workflows/release.yml`이 버전 단일출처 검사 → 테스트 → 라이선스 감사 → Windows/macOS 빌드 → 빌드된 앱 스모크 테스트 → zip과 `SHA256SUMS.txt`를 붙인 GitHub Release를 실행합니다. macOS arm64 zip은 GitHub의 `macos-15`(Apple Silicon) 러너에서 최선 노력(best-effort) 빌드로 만듭니다.

## 로드맵 및 지원

- **v0.7.6 — 패치: 파츠 `.aseprite` 내보내기 · 에러 원인 표시 · 웹 데모 셸 동기화** — 데스크톱 저장 브리지가 `.aseprite`를 허용하도록 고쳤고(확장자 허용 목록에 빠져 *Export .aseprite*가 `E_EXT`로 실패), 파츠 내보내기 토스트에 실제 원인을 보여 주며 브리지가 `~/.gridlock/logs/app.log`에 기록합니다. GitHub Pages 셸(`gridlock/web/index.html`)도 0.7.5 스튜디오 UI(한 줄 힌트, 면별 텍스처, 3D 크게 보기)와 동기화했습니다. 테스트 751 → 753. 패키지 버전 `0.7.6`.
- **v0.7.5 — 세트 일관성 · 3D 미리보기 · 품질 린트 · 빽빽한 격자 예산과 후보 지연 계산 · UI 문구·i18n 정리** — 고정 팔레트 매칭(`--palette-file`), 세트 전체 한 pitch(`sheet --pitch` / `--pitch-lock`), 발 기준선 정렬(`--align-baseline`), 타일 이음새 검사(`gridlock seam`), Godot `.tres` 엔진 메타데이터(`sheet --engine godot`), 3D 미리보기(`gridlock view3d`, 스튜디오 3D 미리보기·면별 텍스처, OBJ/GIF 내보내기), 결정론적 `quality_lint`(자문용 — 검증 대기), 빽빽한 격자 20초 상한과 사유 기록, 후보 지연 계산(눌러서 계산·캐시·실패 재시도), 4개국어 UI 문구·i18n 정리(한 줄 안내 + 툴팁 상세, 로컬라이즈된 파일 선택). 테스트 632 → 751. 패키지 버전 `0.7.5`.
- **v0.7.0 — CLI 자동화(JSON + 종료 코드) · 폴더 배치 · MCP 서버** — 모든 CLI 명령이 `--json`을 받고(한 객체: `ok`, `command`, `exit_code`, `input`, `outputs`, `pitch`, `palette_count`, `warnings`, `mixel_warning`, `error{code,message}`) 이유별 종료 코드로 끝납니다(0 성공, 2 입력 오류, 3 격자 불확실·배치 부분 실패, 6 파일 없음, 7 변환 실패, 8 출력 쓰기 실패). `gridlock batch`는 폴더를 변환하고(선택 `--recursive`) 파일 하나가 실패해도 계속하며 실패마다 `error_code` / `error_message`를 기록하고, 폴더 전체 피치를 고정하는 `--pitch-lock` / `--pitch`(`--palette-lock` 옆)와 `--json`의 `outcome`(`ok` / `ambiguous` / `partial_failure` / `failed`)·`summary`·`files`를 더했습니다. 선택 설치 **MCP 서버**(`gridlock mcp`, extra `.[mcp]`)는 도구 4개 — `convert`, `batch`, `sheet`, `parts` — 를 같은 JSON 계약으로 노출합니다. 레거시 정리, `mixel_warning_failed`를 조용히 삼키지 않고 기록, tautology 테스트 수정. 테스트 584 → 632. 패키지 버전 `0.7.0`.
- **v0.6.5 — 파츠 분할(베타) · mixel 진단 · 시트 `lock_grid` · `shared_order` 팔레트 모드 · 접이식 패널** — 1× 스프라이트에서 파츠 제안, 선으로 분리(그은 선의 셀이 절단선, 끝은 최단 경로), 경계 브러시, 병합 / 삭제(픽셀은 국경 최장 이웃으로 흡수, Undo 가능) / 숨기기 / 이름 바꾸기, .aseprite + 파츠 ZIP 내보내기; 지운 번호는 다시 쓰지 않음. `mixel_warning`은 두 색이 섞인 셀을 표시(진단 전용, golden 0 diff, Pixelize에서는 끔), `--lock-grid`는 시트 모든 프레임을 프레임 0의 격자로 샘플링, `shared_order`는 프레임 0 팔레트 슬롯을 잠그고 새 색을 뒤에 추가, 오른쪽 패널은 접이식. 테스트 437 → 584. 패키지 버전 `0.6.5`.
- **v0.5.9 — MotW 대화상자 로케일화 · 브라우저 데모(GitHub Pages + Pyodide)** — Windows `Python.Runtime.dll` Mark-of-the-Web 시작 오류 대화상자가 OS UI 로케일을 따릅니다(기본 영어, `ko`일 때만 한국어). 제로서버 웹 데모가 같은 스튜디오를 Pyodide(314.0.8 고정, Python 3.14 + NumPy + Pillow WASM)로 브라우저에서 돌립니다: 같은 API의 인메모리 `WebBridge`(업로드, Snap/Pixelize, A0 HITL, 지우개, 마스크, 팔레트, 프레임 + Sheet ZIP, 팔레트 락, PNG/.gpl/ZIP 내보내기, 4개 국어), 첫 로드에 ~25–40MB 다운로드·로컬 처리만 한다는 안내, 웹 모드 배너·미세 피치 토스트(데스크톱 Releases 링크), SharedArrayBuffer 없이 단일 Web Worker에 `postMessage`, `scripts/build_web.py`와 GitHub Pages 워크플로. 코어: wasm32 numpy용 `topology.py` 런 길이 `np.intp` 캐스팅(골든 168건 0 diff). 테스트 301 → 319.
- **v0.5.8 — 결과 도트 클릭 → 팔레트 스와치 하이라이트** — `보호 마스크`·`배경 지우개`가 꺼져 있을 때 Split(오른쪽 After)/After/Grid 뷰의 결과 도트를 **4px 이하 순수 클릭**으로 누르면, 오프스크린 캔버스에서 그 1× 픽셀을 즉시 샘플링해(서버 왕복 없음) `alpha=0`이면 `#0`(투명), 아니면 RGB가 일치하는 팔레트 인덱스(없으면 최소 거리) 스와치에 `.picked` 테두리를 두르고 팔레트 아래에 `선택: #7 · #8A2B1F`처럼 표시한다. 드래그/팬·분할 핸들·Before 영역 클릭은 무시하고, `Esc`·새 업로드·프레임 전환·팔레트 Undo/Redo에서 초기화된다. i18n 4개 국어 165키.
- **v0.5.7 — CJK 파일명 · 배경 제거 토글 · 배경 지우개 · 활 구멍 HITL** — Windows cp949에서 한국어/중국어/일본어 파일명이 깨지지 않게 다운로드 헤더를 RFC 5987(`filename` ASCII 폴백 + `filename*=UTF-8''…`)로 통일하고 내보내기 이름은 원본 파일 줄기를 쓰며, ZIP은 UTF-8 플래그(0x800)를 명시하고, CLI·배치의 stdout을 UTF-8(`errors="replace"`)로 재설정해 cp949 콘솔에서 크래시하지 않는다. `배경 제거` 토글(`bg_remove: auto | off`)은 프레임별로 저장되고 캐시 키에 들어가 off면 전체를 불투명 유지한다. `배경 지우개`(매직 완드, `POST /frames/{fid}/a0-wand`)는 클릭한 원본 좌표에서 ΔE ≤ 0.08 4-연결 영역을 지워 같은 Undo 스택에 쌓고 1회 Undo로 원복한다. A0 HITL 4번째 제안 `enclosed_bg_holes`(윤곽선 안에 갇힌 단색 배경 구멍, 전경의 0.2%~15%)는 감지만 하고 적용/무시/Undo를 제공한다. i18n 4개 국어 163키.
- **v0.5.6 — 극한 속도 최적화 · 고해상도 자동 Pixelize** — 출력을 1비트도 바꾸지 않고 Stage A 병목을 제거했다: A0 단색 배경 플러드필을 모서리별 OKLab 통과 판정 + 스팬 채우기로(1344×756: 11.0초 → 0.22초), A4 동색 컴포넌트를 행 런 + 벡터 유니온파인드로, 더블픽셀 시험을 제자리(in-place)로(448×252: 19.4초 → 1.9초), A3 k-means 거리를 도트곱으로(1e-9 동점은 정확식으로 재확인), A2 리더 클러스터링은 평탄 정렬 배열로, Pixelize 모드는 A1 격자 탐색 없이 `pixelize_dims`로 격자를 만든다. 골든 168건 0 diff(semantic digest 그대로), Gate A1 8/8, Gate A2 grid_exact 0.8828 · aligned 0.8109 유지. 고해상도 Snap 업로드(장변 > 1024px)는 즉시 Pixelize로 열고 현재 슬라이더 크기(기본 64)를 쓰며, 4개 국어 배너("고해상도라 Pixelize로 빠르게 열었어요")에 **Snap으로 재시도**(기존 6초 예산 경로)와 닫기를 둔다. ≤1024px 업로드는 그대로다. 진행률은 다음 단계까지 서서히 올라가 멈춘 것처럼 보이지 않는다.
- **v0.5.5 — A3 가중치 수정 · A2 소수 피처 · A0 HITL 제안** — `complete_linkage_merge`가 각 클러스터의 실제 누적 가중치를 받도록 고쳤고, `build_ramp`는 관측 셀 색이 실제로 배정되는 팔레트 슬롯만 남긴다(골든 168건 팔레트 색 수 1077 → 941). A2가 선언만 되어 있던 `minority_ratio`/`minority_delta_e`(스펙 §5.2)를 구현해 셀 안 고대비 소수 피처를 대표색으로 보존한다. A0는 워터마크·이중 배경·바닥 반사 3종을 감지만 해 HITL 제안(자동 삭제 금지)으로 띄우고, Studio의 적용/무시와 프레임별 Undo(1회 원복)를 제공한다. 무시한 종류는 프레임별로 기억한다. Gate A1 8/8, Gate A2 grid_exact 평균 0.8828 (aligned 0.7395 → 0.8109), 골든 168건 중 54건 변동(모두 corrupt; 원본 0 diff; 평균 aligned 0.8015 → 0.8559; 최대 −0.016).
- **v0.5.0 — A1 격자 탐지 ablation** — Step 1: `term2` 0/0 가드(단색 전경은 중립값 0.5) + coarse 표본 32 → 64행; Step 4: `term4` 복잡도 페널티 `T4_SCALE = 0.9`(calibration 2건 구제, 역행 0). Step 2(coarse top3 → top5)·Step 3(비정수 후보 게이트)는 calibration 실측 후 rollback(개선 0; 36% 비용 / 1건 손실). Gate A1 clean_nearest 100%, Gate A2 grid_exact 평균 0.8828(0.875→), 골든 168 중 2건 변동(오답→정답 1, 오답→오답 1), 나머지 0 diff.
- **v0.4.5 — Pixelize 종횡비 · 고해상도 토스트 통일 · 스튜디오 i18n** — Pixelize가 원본 종횡비를 유지(장변 = 목표, 단변 비례; 16:9 → 64×36, 정사각형 입력은 비트 동일) / `E_HIGH_RES_SNAP`가 첫 업로드와 `+ 프레임 추가` **양쪽**에서 같은 전용 토스트 + 원클릭 Pixelize 버튼을 보임(토스트는 항상 최상단 레이어) / 스튜디오 EN · KO · JA · ZH — 헤더 언어 선택기(즉시 반영·저장·언어 자동 감지), `t(key, params)` 플레이스홀더, 139키 4개 언어 패리티 테스트 / 4개 국어 README.
- **v0.4.2 — 프리뷰 속도 · UX 수정** — `E_HIGH_RES_SNAP` 전용 안내 + 원클릭 Pixelize 재시도(보관 `File`은 재시도·토스트 닫힘·새 업로드에서 해제) / 추가·전환한 프레임이 후보 카드 3개·`bg`·시간을 함께 표시 / `자동 복귀`가 격자 입력칸을 자동 결과로 동기화 / 프레임별 A0 + A1 단계 캐시(`source_hash` + `mask_version` 키) / 새 프리뷰는 같은 프레임의 진행 중 프리뷰만 선점 취소 / A4 토폴로지 벡터화(256px 스프라이트 1460 → ~295ms, 골든 168건 0 diff).
- **v0.4.1 — 핫픽스: 프레임 격리 · 취소** — preview/palette/mask/export가 요청한 `frame_id`의 프레임 상태를 읽고 씀(프레임별 상태·undo/redo 스택·manual·mode) / `+ 프레임 추가`·필름스트립 드롭은 항상 append, `파일 열기`는 새 프로젝트 / 협력적 취소(`threading.Event`, `POST /jobs/{id}/cancel`, A0~A4·A1 탐색 루프 안 검사, 커밋 락 안 재확인) / Snap 고해상도(`max(w,h)>1024`) A1 시간 예산 6초 — 1024 이하 경로는 1비트 동일 / Pixelize 크기 슬라이더 최대값 `min(256, 원본 장변)`, Pixelize에서 격자 적용 시 Snap 자동 전환.
- **v0.4.0 — 실기 버그 6건 수정** — 필름스트립 프레임 전환 시 캔버스·후보·원본 교체(시퀀스 가드) / 최상단 `%` 단계별 로딩 오버레이·취소 / Pixelize 직행 업로드(`mode=pixelize`, Snap A1 생략)·1024 초과 안내 / Pixelize `target_size > 원본` 클램프 / 직접 입력 W×H↔pitch 전환 시 현재 값 자동 채움·소수 입력 / Ctrl+V 오버레이 즉시 표시·다중 프레임 추가, Ctrl+C 결과 PNG 클립보드 복사.
- **v0.3.5 — 전수 구멍 감사 · 하드닝** — 입력 경계(CLI `--pitch/--grid`, 스튜디오 수동 격자) / `batch` 자기 출력 재탐색 차단·심볼릭 링크 안전·Windows 예약어·대소문자 충돌 `~2` / 서버 동시 락 잡 `409`·커밋 직전 취소 재확인·프레임 ID 검증·`scale` 엄격 검증·ZIP 64MB 상한 / 스튜디오 UI 락 중 편집 잠금·삭제 후 필름스트립 회복·배너 갱신 / 스테이징·fd·RSS 스트레스 재검증.
- **완료:** M0 베이스라인 · M1 Stage A (Gate A1 100%, Gate A2 87.5%) · M2 로컬 서버 보안 + 성능 예산 · M3 Stage B + 익스포터 · Desktop Studio (A-17) · v0.1.5 스튜디오 안정화 · v0.2.0 단독 `.exe` / `.app` 패키징 + 자동 릴리즈 파이프라인 (A-19) · v0.2.5 A1/A0 벡터화·조건부 노이즈 디노이즈·스튜디오 스트레스 테스트 · v0.3.0 격자 직접 입력, 폴더 배치 CLI, 다중 프레임 시트 스튜디오 + 원자적 팔레트 락, Gate A3 관측 하네스 · v0.3.5 전수 구멍 감사 하드닝 · v0.4.0 실기 버그 6건 수정 · v0.4.1 프레임 격리 + 협력적 취소 · v0.4.2 프리뷰 캐시 · 선점 취소 · A4 가속 · v0.4.5 Pixelize 종횡비 · 고해상도 토스트 통일 · 스튜디오 i18n · v0.5.0 A1 격자 탐지 ablation · v0.5.5 A3 클러스터 가중치 병합 · A2 소수 피처 보존 · A0 HITL 배경 제안 · v0.5.6 비트 동일 속도 최적화 · 고해상도 자동 Pixelize · v0.5.7 CJK 파일명 · 배경 제거 토글 · 배경 지우개 · 활 구멍 HITL · v0.5.8 도트 클릭 팔레트 하이라이트 · v0.5.9 MotW 로케일 대화상자 · 브라우저 데모.
- **미채택 (v0.3.0 Stretch):** 2차 도함수 경계 보조 신호 — `bilinear`는 0.5→0.75로 올랐지만 `bicubic`이 0.375→0.25로 하락해 "타 카테고리 하락 없음" 규칙에 따라 기각(캘리브레이션 전용 실험).
- **v0.6.0 — ComfyUI 커스텀 노드 · Sheet ZIP 아틀라스 팔레트 모드 · 비트 동일 속도 최적화** — 수동 설치 ComfyUI 노드(`GridLock Normalize`, `GridLock Save Assets`; `alpha_cutoff=200` 기본, 예제 워크플로에 `LoadImage.MASK → mask` 연결), Sheet ZIP `shared` / `per_frame` 아틀라스 팔레트 모드 + `gridlock sheet` CLI, 비트 동일 1.9×–4.2× 데스크톱 / 2.1×–2.6× WASM 속도 향상. 패키지 버전 `0.6.0`.

전체 마일스톤(v0.1.0 → v0.7.6): [`CHANGELOG.md`](CHANGELOG.md).

*소식이 궁금하면 Star 또는 sponsor를 눌러 주세요.*
