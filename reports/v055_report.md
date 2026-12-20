# GridLock v0.5.5 — A3 가중치 수정 · A2 소수 피처 보존 · A0 HITL 3종 제안

- **날짜**: 2026-12-20
- **근거**: `reports/v050_step0_diagnosis.md` 우선순위 5~7
- **데이터 격리**: minority 임계치 검증은 `split=calibration`(16카테고리×20원본)만. `split=evaluation`은 모든 구현 후 최종 1회(`reports/gate_a2_eval.json`, aligned 평균 0.7395 → 0.8109, grid_exact 0.8828 유지).

## 1. A3 `complete_linkage_merge` 가중치 인덱스 버그 · `build_ramp` 빈 슬롯

| | v0.5.0 | v0.5.5 |
|---|---|---|
| 클러스터 가중치 | `u_ws[:len(centers)]` (고유색 목록 앞 k개) | `np.bincount(labels, weights=u_ws)` (실제 누적 가중치) |
| 램프 슬롯 | `build_ramp` 전체를 그대로 채택 | 관측 셀 색이 최근접 배정되는 슬롯 + sRGB8 중복 제거만 유지 |
| 골든 168건 팔레트 색 합 | 1077 | 941 |
| 골든 168건 aligned 평균 | 0.8015 | 0.8559 |

- 골든 168건 변동 **54건** — 전부 `corrupt/*`(bicubic 8·jpeg_q90 8·jpeg_q60 8·gaussian_blur 8·gaussian_noise 8·scale_odd 6·bilinear 5·salt_pepper 3). **`orig/*` 40건 변동 0**.
- 정렬 정확도: 개선 36건 · 악화 3건(최대 −0.0156 `bilinear/tile_16_156`), exact(≥0.9999) 77 → 83, **exact 상실 0**.
- 대표 개선: `jpeg_q60/background_32_496` 0.3350 → 0.9453, `gaussian_blur/tile_16_156` 0.2539 → 0.8398, `salt_pepper/tile_32_428` 0.4941 → 1.0000.
- 단위 테스트 2건: 가중치 큰 쪽 색 수렴, `build_palette`가 전달하는 가중치 합 = 입력 총합.

## 2. A2 `minority_ratio` / `minority_delta_e` 정식 구현 (스펙 §5.2)

- **구현** (`gridlock/sampler.py`): 셀별 가중 2-means(초기 셀 평균·최원점), `ratio = w_minor/(w_dom+w_minor)`, `ΔE_OK(minor, dom)`. 조건 `0.15 ≤ ratio ≤ 0.45` ∧ `ΔE ≥ 0.25` ∧ 8-이웃 대표색 중 하나가 minority 중심과 `ΔE < 0.08` → 셀 대표색을 minority 중심으로 대체. `minority_ratio=None`이면 비활성.
- **메모리**: 셀 variance는 프리픽스 합 패스(1평면)·스트립 패스에 추가해 16MP 스트리밍 예산을 유지했다. 스트립 경로와 프리픽스 경로의 채택 결과가 같은지 테스트로 고정.
- **calibration 실측** (전체 320케이스): 채택 **3케이스 / 4셀** — bicubic 2(`tile_32_411` 1, `background_32_479` 1·2), bilinear 1(`character_32_275` 1). `clean_nearest`·`phase_offset`·`jpeg_q90`·`jpeg_q60`·`gaussian_blur`·`gaussian_noise`·`salt_pepper`·`palette_reduce`·`contrast_saturation`·`alpha_blend_*`·`mixed_alpha_edge`·`pixel_jitter` 채택 0.
- **임계치 결정 근거**: 스펙 값 `[0.15, 0.45]` 유지. 하한을 0.10으로 낮추면 +2케이스(6셀), 0.05로 낮추면 salt_pepper 44·gaussian_noise 19셀 오탐(비중 5~8%의 1px 잡음이 0.25 ΔE를 넘음). `[0.15, 0.45]`가 노이즈 없는 유일한 구간.
- **단위 테스트 4건**: 고대비 4×4 블록(25%) 보존, 저대비(ΔE<0.25) 무시, 기본 경로 무변경, 프리픽스↔스트립 동치.

## 3. A0 HITL 3종 제안 (감지만 — 자동 삭제 금지)

| 종류 | 감지 조건 | calibration FP |
|---|---|---|
| `corner_watermark` | 비주 컴포넌트, 전경의 3% 미만, bbox가 모서리 20% 구역 | 0/16(clean·phase_offset) |
| `double_background` | 경계 4-인접 최빈 색(경계 25%↑)·ΔE≤0.06 전경 영역 ≥ 전경 1% | 0/16 |
| `floor_reflection` | 수직 반사 IoU ≥ 0.55, 반사부 대비/알파 < 주 전경의 85% | 0/16 |

- 합성 3케이스 검출 확인: 워터마크 324px, 이중 배경 38,116px(`#C8C8C8`), 반사 11,652px(symmetry 0.96, contrast 0.329).
- **자동 삭제 없음**: `step_a0`의 `fg` 무변경. `detect_a0_suggestions`는 후보 마스크만 반환.
- **Studio**: 상단 `#hitl-banner`(제안별 `적용`/`무시`, `배경 되돌리기`), 프레임별 `hitl.json`(ignored·undo 스택, `hitl/<id>.bin` bool 팩). 적용 시 undo 스택 push → `hitl_version` 갱신으로 A0/A1 캐시 무효화 → 마지막 파라미터로 재렌더. Undo 1회 원복. 무시한 종류는 파라미터를 바꿔도 재노출 0.
- API 테스트 8건. i18n `hitl.*` 12키 × 4언어(139 → 150키, 패리티 통과).

## 4. 검증 요약

- pytest (실제 출력): v0.5.0 태그 트리 수집 **253** = 247 passed + 6 skipped(E2E, playwright 미설치). v0.5.5 트리 수집 **268** = 253 + 신규 `tests/test_v055.py` **15건**(`test_v042.py` E2E 시간 행 검사 1건 수정은 건수 변화 없음). playwright 설치 후 실행 결과 **268 passed, 0 skipped, 0 failed** (`pytest -q`: 268 passed in 150.61s).
- v0.2.5 스냅샷 `reports/golden_digests_v020.json`(8케이스) 중 `gaussian_noise_k8`·`pixelize_t16` 2건 갱신(digest·palette_hex) — A3 팔레트 변경의 직접 결과.
- 골든: 168건 중 54건 변동(위 표), `--check` **0 diff**.
- Gate A1: 8/8 (100%). Gate A2: grid_exact 0.8828(변동 없음), aligned 0.8109.
- 라이선스: 0 copyleft. 버전 0.5.5 (pyproject · `__init__`).
- 속도 — v0.5.0(v0.5.0 태그 worktree)과 v0.5.5를 같은 조건(유휴, 교대 실행 4회×3반복 중앙값)으로 A/B 측정:
  - 256px 266 → 283 ms (1.06×), 512px 528 → 553 ms (1.05×), 1024px 1586 → 1627 ms (1.03×).
  - 차이는 **3~6%** — A2 셀 분산 계산 추가분이지 머신 부하가 아니다. 앞선 보고의 485/802/2514 ms 는 VM 부하 상태에서의 측정이었다(load avg 1.3~1.6).
  - 성능 예산(§9.2 Stage A 1024px < 2.0s): `scripts/perf_budget.py` 5회 **1032~1382 ms**, 전부 PASS. `speed.py` 3회 중앙값 1590~1790 ms 로도 2.0s 미만.
- 속도 비고: 같은 조건에서 minority on/off 차이 1~3%(채택 0셀). 잔여 항목 없음.

## 5. 남은 확인 (사용자)

- 실기 UI(배너 클릭 흐름, 언어별 배너 문구)는 헤드리스 E2E로 검증하지 않음 — 수동 확인 권장.
- A2 minority는 calibration에서 3케이스(4셀)만 발동. 실사용 이미지에서의 체감은 v0.5.5 실기로 확인 필요.
- 1024px 초과 6초 Snap 가드, `1×` Indexed PNG(`mode=P`, `tRNS=0`)는 변경 없음.
