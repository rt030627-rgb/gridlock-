# GridLock

[English](README.md) | **한국어**

[![CI](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml/badge.svg)](https://github.com/rt030627-rgb/gridlock-/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-blue.svg)](https://www.python.org/)

**0토큰 결정론 픽셀 아트 정규화기 + 로컬 스튜디오.** 흐릿하거나 확대된, JPEG로 뭉개진 이미지에서 깨끗한 픽셀 격자를 복원하고, 위상(topology)을 정리하고, 배경을 지워 게임에 바로 쓰는 Indexed PNG·`.gpl` 팔레트·Aseprite JSON으로 내보냅니다. AI 모델 없이 전부 오프라인에서 돌아갑니다.

![GridLock 스튜디오 — 고양이 Before/After Split](docs/assets/studio-cat-split.png)

![GridLock 스튜디오 — 이터널 리턴 Before/After Split](docs/assets/studio-chibi-split.png)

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

압축을 풀고 `GridLock.exe`(Windows) 또는 `GridLock.app`(macOS)을 실행하세요.

**Windows — SmartScreen.** 다운로드한 zip에는 Mark-of-the-Web이 붙어 첫 실행 때 "Windows에서 PC를 보호했습니다"가 뜰 수 있습니다 → **추가 정보** → **실행**. 그래도 실행 후 Python.Runtime.dll 차단 오류가 나면 ZIP 속성에서 **차단 해제**를 체크해 다시 풀거나, PowerShell에서 `Get-ChildItem -Path "<압축 해제 폴더>" -Recurse | Unblock-File`를 실행하세요.
(서명되지 않은 빌드입니다.)

**macOS — 첫 실행.** ad-hoc 서명만 되어 있어 공증(notarization)은 없습니다.
- **macOS 15(Sequoia) 이상:** 한 번 실행을 시도하면 차단됨 → *시스템 설정 › 개인정보 보호 및 보안* → **그래도 열기** → 암호 확인.
- **macOS 14 이하:** 앱 우클릭 → **열기** → **열기**.
- 고급 사용자용: `xattr -dr com.apple.quarantine /Applications/GridLock.app`.

**업데이트.** GridLock을 종료하고 앱 폴더를 새 번들로 교체하세요(프로젝트는 `~/.gridlock`에 남습니다).
**삭제.** 앱 폴더와 `~/.gridlock`(프로젝트·설정·로그)을 지우세요.

**그 밖의 플랫폼.** Intel Mac·Linux: 소스에서 `pip install -e ".[web,app]"` 후 `gridlock app`.

### 다운로드 검증

각 릴리스에 `SHA256SUMS.txt`가 첨부됩니다. `sha256sum -c SHA256SUMS.txt`(Linux/macOS) 또는 PowerShell에서 `Get-FileHash .\GridLock-*.zip -Algorithm SHA256`으로 확인하세요.

## 주요 기능

- **0토큰 결정론 Stage A** — A0 배경 키 → A1 격자 복원 → A2 셀 샘플링 → A3 팔레트 → A4 위상 정리 → A5 셀아웃, 바이트 단위로 동일하게 재현됩니다.
- **분수 피치 복원** — FFT 서브빈 포물선 보간으로 비정수 확대 배율(예: 1024/48 = 21.333)까지 찾습니다.
- **고대비 Orphan 보호** — 1×1 눈동자·볼터치·하이라이트가 노이즈로 삭제되지 않도록 OKLab ΔE ≥ 0.15 가드로 보존합니다.
- **배경 제거** — 단색·체커보드 배경 키와 1px JPEG 링잉 띠 제거로 index 0을 투명으로 만듭니다.
- **게임용 내보내기** — Indexed PNG(`IHDR` 컬러 타입 3 + `tRNS`), GIMP/Aseprite `.gpl`, Aseprite JSON, 또는 셋을 묶은 `.zip`. 스튜디오 내보내기는 1× / 4× / 8× 확대(NEAREST)를 지원합니다(기본 1× 그대로).
- **Stage B 일관성 게이트** — 스프라이트 시트 게이트 8종(팔레트·알파·높이 드리프트·지면 정렬·중심 드리프트·폭 드리프트·아웃라인·플리커/루프 이음), 신장 보정, 패커, 멀티 시트 분할.
- **로컬 전용 데스크톱 스튜디오** — 3단 바닐라 JS 스튜디오(후보·분할 비교·팔레트 편집·마스크 브러시·Undo/Redo·줌/팬). `127.0.0.1`에만 열리고 일회용 `#token=` 세션 교환을 씁니다.
- **v0.3.0 — 격자 직접 입력** — `gridlock snap --pitch K|KX,KY` 또는 `--grid WxH`(스튜디오 직접 입력 폼 포함)로 후보 탐색을 건너뛰고 위상 탐색만 실행합니다. 격자가 불확실하면 `ambiguous` 배너가 뜹니다.
- **v0.3.0 — 폴더 배치 CLI** — `gridlock batch <in> -o <out>`은 한 장씩 스트리밍 처리, `--recursive`로 상대 하위 경로 보존, 기존 출력은 기본 건너뜀(`--overwrite` 시 덮어쓰기), `--palette-lock` / `--palette-file`, `--scale 1|4|8`, JSON 리포트를 지원합니다.
- **v0.3.0 — 다중 프레임 시트 스튜디오** — 이미지 2장 이상을 드롭하면 필름스트립이 뜨고, 전 프레임 원자적 팔레트 락(진행률·취소)과 `sheet.png`·`sheet.json`·`palette.gpl`을 묶은 ZIP(좌표까지 같은 배율로 확대)을 내보냅니다.
- **카피레프트 의존성 0개** — 코어 의존성은 Pillow·numpy뿐(MIT/BSD/Apache만), `check_licenses.py`가 전체 의존성 클로저를 감사합니다.

## 벤치마크

| 지표 | 결과 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 손상 16개 카테고리 평균) | **87.5%** (≥ 80% 통과) |
| 16MP 피크 메모리 | **137.5 MB** (< 150 MB, VmHWM 증분 78 MB) |
| 16MP 처리 시간 | **12.9 s** |
| phase_preview p95 | **29.43 ms** (예산 50 ms) |
| Stage A 1024px | **942.2 ms** (예산 2000 ms) |
| 테스트 | **231 passed** |
| 의존성 라이선스 감사 | **0 copyleft** |
| 패키지 앱 스모크 테스트 | `--smoke-test` (정적 → 세션 교환 → Stage A → PNG 내보내기) |

남은 약점(평가 세트 튜닝 없이 기록): bicubic 37.5%, scale_odd 50%, bilinear 50%. 노이즈 2종(gaussian_noise 87.5%, salt_pepper 100%)은 v0.2.5의 A0 조건부 3×3 메디안으로 개선됐습니다.

## 구조

| 모듈 | 역할 |
| :--- | :--- |
| `gridlock/preprocess.py` | A0: 헤더 상한, 알파/체커/단색 배경 판정, 블렌드 링 제거 |
| `gridlock/grid_recover.py` | A1: 프로파일, 수축 정규화, FFT + 자기상관 + 런길이 후보, 정수경계 DP + MDL λ_cell, 쌍 평가 |
| `gridlock/sampler.py` | A2: 면적 가중 샘플링, 알파 히스테리시스, 리더 클러스터링, 가중 중앙값 |
| `gridlock/palette.py` | A3: K-Means++, 완전연결 병합, OKLCH 램프, 프리셋 파서, 베이어 디더 |
| `gridlock/topology.py` | A4 정리(orphan·double-pixel·stray), A5 셀아웃 |
| `gridlock/pipeline.py` | Stage A 오케스트레이션 + 진단 리포트(`GLSD1` 시맨틱 다이제스트) |
| `gridlock/stage_b.py` | Mode A-Sheet, 게이트 8종, 신장 보정, 패커, Aseprite JSON |
| `gridlock/server/` | FastAPI 로컬 스튜디오: 업로드, 라이브 프리뷰, 내보내기, 보안(허용목록·`#token` 교환·If-Match·Origin), 네이티브 저장 브리지(`bridge.py`), 패키지 스모크 테스트(`smoke.py`) |
| `packaging/` | 데스크톱 앱 진입점, PyInstaller 스펙, 아이콘 생성기, 릴리스 제약 파일 |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `batch` / `serve` / `app`, 종료 코드 0/2/3/4/5 |
| `gridlock/batch.py` | v0.3.0 폴더 배치: 상대 경로 보존, skip/overwrite, 팔레트 락, 파일별 오류 격리 |
| `gridlock/server/sheet.py` | v0.3.0 다중 프레임 시트: 프레임 인덱스, 원자적 팔레트 락 잡, 배율 동기화 시트 ZIP |
| `scripts/eval_real.py` | v0.3.0 Gate A3 관측 하네스 (`split=real`, 관측 전용) |
| `gridlock/filename_safety.py` | v0.3.5 파일명 안전 정제: Windows 예약 장치명·끝 점/공백·경로 성분 제거 |
| `gridlock/server/progress.py` | v0.4.0 Stage A 단계별 진행률(% 오버레이용, 인메모리) |
| `gridlock/server/frames.py` | v0.4.1 프레임별 상태(격자·팔레트·마스크·params·A0 캐시) |
| `gridlock/server/compute.py` | v0.4.1 협력적 취소 잡 레지스트리(진행률·취소·커밋 락) |
| `gridlock/cancel.py` | v0.4.1 취소 신호·1024px 고해상도 Snap 시간 예산 |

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

- **v0.4.1 — 핫픽스: 프레임 격리 · 취소** — preview/palette/mask/export가 요청한 `frame_id`의 프레임 상태를 읽고 씀(프레임별 상태·undo/redo 스택·manual·mode) / `+ 프레임 추가`·필름스트립 드롭은 항상 append, `파일 열기`는 새 프로젝트 / 협력적 취소(`threading.Event`, `POST /jobs/{id}/cancel`, A0~A4·A1 탐색 루프 안 검사, 커밋 락 안 재확인) / Snap 고해상도(`max(w,h)>1024`) A1 시간 예산 6초 — 1024 이하 경로는 1비트 동일 / Pixelize 크기 슬라이더 최대값 `min(256, 원본 장변)`, Pixelize에서 격자 적용 시 Snap 자동 전환.
- **v0.4.0 — 실기 버그 6건 수정** — 필름스트립 프레임 전환 시 캔버스·후보·원본 교체(시퀀스 가드) / 최상단 `%` 단계별 로딩 오버레이·취소 / Pixelize 직행 업로드(`mode=pixelize`, Snap A1 생략)·1024 초과 안내 / Pixelize `target_size > 원본` 클램프(투명 분단 0) / 직접 입력 W×H↔pitch 전환 시 현재 값 자동 채움·소수 입력 / Ctrl+V 오버레이 즉시 표시·다중 프레임 추가, Ctrl+C 결과 PNG 클립보드 복사.
- **v0.3.5 — 전수 구멍 감사 · 하드닝** — 입력 경계(CLI `--pitch/--grid` 0·음수·NaN·inf·1024 초과, 스튜디오 수동 격자 타입/범위) / `batch` 자기 출력 재탐색 차단·심볼릭 링크 안전·Windows 예약어·대소문자 충돌 `~2` / 서버 동시 락 잡 `409`·커밋 직전 취소 재확인·프레임 ID 검증·`scale` 엄격 검증·ZIP 64MB 상한 / 스튜디오 UI 락 중 편집 잠금·삭제 후 필름스트립 회복·배너 갱신 / 스테이징·fd·RSS 스트레스 재검증.
- **완료:** M0 베이스라인 · M1 Stage A (Gate A1 100%, Gate A2 87.5%) · M2 로컬 서버 보안 + 성능 예산 · M3 Stage B + 익스포터 · Desktop Studio (A-17) · v0.1.5 스튜디오 안정화 · v0.2.0 단독 `.exe` / `.app` 패키징 + 자동 릴리즈 파이프라인 (A-19) · v0.2.5 A1/A0 벡터화·조건부 노이즈 디노이즈·스튜디오 스트레스 테스트 · v0.3.0 격자 직접 입력, 폴더 배치 CLI, 다중 프레임 시트 스튜디오 + 원자적 팔레트 락, Gate A3 관측 하네스 · v0.3.5 전수 구멍 감사 하드닝 · v0.4.0 실기 버그 6건 수정.
- **미채택 (v0.3.0 Stretch):** 2차 도함수 경계 보조 신호 — `bilinear`는 0.5→0.75로 올랐지만 `bicubic`이 0.375→0.25로 하락해 "타 카테고리 하락 없음" 규칙에 따라 기각(캘리브레이션 전용 실험).
- **계획:** ComfyUI 커스텀 노드 · 배치 스프라이트시트 UI.

*소식이 궁금하면 Star 또는 sponsor를 눌러 주세요.*
