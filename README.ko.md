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
pip install -e .            # 네이티브 창 모드: pip install -e ".[app]"
gridlock app                # 로컬 데스크톱 스튜디오 실행
gridlock snap input.jpg -o output.png   # 0토큰 CLI
```

## 주요 기능

- **0토큰 결정론 Stage A** — A0 배경 키 → A1 격자 복원 → A2 셀 샘플링 → A3 팔레트 → A4 위상 정리 → A5 셀아웃, 바이트 단위로 동일하게 재현됩니다.
- **분수 피치 복원** — FFT 서브빈 포물선 보간으로 비정수 확대 배율(예: 1024/48 = 21.333)까지 찾습니다.
- **고대비 Orphan 보호** — 1×1 눈동자·볼터치·하이라이트가 노이즈로 삭제되지 않도록 OKLab ΔE ≥ 0.15 가드로 보존합니다.
- **배경 제거** — 단색·체커보드 배경 키와 1px JPEG 링잉 띠 제거로 index 0을 투명으로 만듭니다.
- **게임용 내보내기** — Indexed PNG(`IHDR` 컬러 타입 3 + `tRNS`), GIMP/Aseprite `.gpl`, Aseprite JSON, 또는 셋을 묶은 `.zip`.
- **Stage B 일관성 게이트** — 스프라이트 시트 게이트 8종(팔레트·알파·높이 드리프트·지면 정렬·중심 드리프트·폭 드리프트·아웃라인·플리커/루프 이음), 신장 보정, 패커, 멀티 시트 분할.
- **로컬 전용 데스크톱 스튜디오** — 3단 바닐라 JS 스튜디오(후보·분할 비교·팔레트 편집·마스크 브러시·Undo/Redo·줌/팬). `127.0.0.1`에만 열리고 일회용 `#token=` 세션 교환을 씁니다.
- **카피레프트 의존성 0개** — 코어 의존성은 Pillow·numpy·scipy뿐(MIT/BSD/Apache만).

## 벤치마크

| 지표 | 결과 |
| :--- | :--- |
| Gate A1 (clean nearest) | **100%** |
| Gate A2 (`grid_exact`, 손상 16개 카테고리 평균) | **83.59%** (≥ 80% 통과) |
| 16MP 피크 메모리 | **137.5 MB** (< 150 MB) |
| 테스트 | **110 passed** |
| 의존성 라이선스 감사 | **0 copyleft** |

남은 약점(평가 세트 튜닝 없이 기록): bicubic 25%, scale_odd 37.5%, bilinear 50%, gaussian_noise / salt_pepper 62.5%.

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
| `gridlock/server/` | FastAPI 로컬 스튜디오: 업로드, 라이브 프리뷰, 내보내기, 보안(허용목록·`#token` 교환·If-Match·Origin) |
| `gridlock/cli.py` | `snap` / `pixelize` / `bench` / `serve` / `app`, 종료 코드 0/2/3/4/5 |

## 개발

```bash
python3 -m pytest tests/ -q
python3 scripts/check_licenses.py
python3 scripts/gate_a2_eval.py
python3 scripts/perf_budget.py
```

구현 중 발견한 스펙 보정은 [`SPEC_AMENDMENTS.md`](SPEC_AMENDMENTS.md)에 기록합니다(A-01 … A-17b).

## 로드맵 및 지원

- **완료:** M0 베이스라인 · M1 Stage A (Gate A1 100%, Gate A2 83.59%) · M2 로컬 서버 보안 + 성능 예산 · M3 Stage B + 익스포터 · Desktop Studio (A-17).
- **계획:** 독립 실행 `.exe` / `.app` 바이너리 · ComfyUI 커스텀 노드 · 배치 스프라이트시트 UI.

*소식이 궁금하면 Star 또는 sponsor를 눌러 주세요.*
