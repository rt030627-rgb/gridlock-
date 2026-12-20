# GridLock v0.5.0 — A1 격자 탐지 4단계 순차 Ablation 기록

- **날짜**: 2026-12-20
- **범위**: A1 격자 탐지(`gridlock/grid_recover.py`)만. A0·A2·A3·A4·Studio UI 무변경 (A0/A2/A3는 v0.5.5).
- **데이터 격리**: 모든 설계·채택/기각 판단은 `split=calibration`(320케이스 = 16카테고리 × 20원본). `split=evaluation`(Gate A1/A2)은 4단계 확정 후 **최종 1회**만 측정. `split=real`은 관측 전용, 변동 없음.
- **판정 기준**: 공식 `grid_exact` = `cols∈{W,W+1} ∧ rows∈{H,H+1}` (v0.8 §10.3 / SPEC_AMENDMENTS A-14). 보조 지표로 strict = official ∧ `|pitch−true| ≤ ε(p)`, `ε(p)=max(0.05px, 1%×p)` — 게이트 아님, 진단용.
- **기준선(Step 0, `reports/v050_step0_diagnosis.md`)**: calibration official **268/320 (83.75%)**, strict **266/320 (83.1%)**. 실패 54/320: (c)앨리어싱 31, (b)역전 12, (a)누락 11, (d)0. 축 단위 108/640.

## 단계별 요약

| Step | 변경 | calibration official | calibration strict | 역행 | 골든 diff | 속도(1024px 중앙값) | 판정 |
|---|---|---|---|---|---|---|---|
| 0 | 기준선 (v0.4.5) | 268/320 (83.75%) | 266/320 (83.1%) | — | — | ~1.37 s | — |
| 1 | `term2` 0/0 가드 + coarse 표본 32→64행 | **272/320 (85.00%)** (+4) | **270/320 (84.4%)** (+4) | 0 | 0/168 → (64행에서) 1/168 개선 | 1.45 s (변동 범위) | **채택** |
| 2 | coarse top3 → top5 | 272 (0) | 270 (0) | 0 | 5/168 (오답→오답) | **2.28 s (+36%)** | **기각·rollback** |
| 3 | 비정수 후보 게이트 완화 (2변형) | 272 (0) / 267 (−5) | 269 (−1) / 267 | 1 / 다수 | — | — | **기각·rollback** |
| 4 | `term4` 복잡도 페널티 ×0.9 (`T4_SCALE=0.9`) | **274/320 (85.62%)** (+2) | **272/320 (85.0%)** (+2) | 0 | 누적 **2/168** (오답→정답 1, 오답→오답 1) | 변화 없음 | **채택** |

> Step 2·3은 Step 1 위에서 측정. Step 4는 Step 1 위에서 측정. Step 2·3은 rollback 후 Step 4를 적용했다.
> 최종 상태 = Step 1 + Step 4.

---

## Step 1 — `term2` 0/0 결함 수정 + coarse 표본 결함 수정

### 원인 (Step 0 진단)
- `score_candidate` L546: `term2 = 1.0 - min(1.0, wvar/total_var) if total_var > 0 else 0.0`.
- `item_128_159`(128×128 원본, 768×768 입력, 전경 7.1%)는 전경이 **단색 1색** → OKLab L 분산 `total_var ≈ 3.1e-33`(수치적 0).
  - 정답 k=6.0: `total_var == 0` → **term2 = 0.0**
  - 1/2 다운샘플 k=3.0: `wvar = 0` → ratio 0 → **term2 = 1.0**
  - → t1~t3 합에서 −1.0 차이, `gap = 0.9375`로 k=3이 압승. 7케이스(14축)가 모두 3.0을 골랐다(clean_nearest·phase_offset·mixed_alpha_edge·pixel_jitter·bilinear·bicubic·scale_odd).
- coarse 스크리닝 `rows_max=32` (refine은 128). 진단 리포트의 `bicubic/background_48_751`(coarse 1위→refine 역전) 같은 표본 불일치.

### 변경 (`gridlock/grid_recover.py`)
```python
if total_var > 1e-9:
    term2 = 1.0 - min(1.0, wvar / total_var)
else:
    term2 = 0.5        # 순도 정보 없음 — 중립값 (1.0도 0.0도 임의적)
```
- coarse `score_candidate(..., rows_max=64, ...)` (기존 32).

### 결과 (calibration 320)
| | official | strict |
|---|---|---|
| 전 (Step 0) | 268/320 (83.75%) | 266/320 (83.1%) |
| 후 (Step 1) | **272/320 (85.00%)** (+4) | **270/320 (84.4%)** (+4) |

카테고리별 전/후 (official, strict — 20케이스 기준, 변동 있는 카테고리만):
| 카테고리 | official 전→후 | strict 전→후 |
|---|---|---|
| clean_nearest | 19→**20** (+1) | 19→20 (+1) |
| phase_offset | 19→**20** (+1) | 19→20 (+1) |
| mixed_alpha_edge | 19→**20** (+1) | 19→20 (+1) |
| pixel_jitter | 19→**20** (+1) | 19→20 (+1) |
| 나머지 12개 | 변동 없음 | 변동 없음 |
- **역행 0.** `clean_nearest` **20/20 (100%)** 달성 (전 19/20).
- 구제 4케이스: `item_128_159` × {clean_nearest, phase_offset, mixed_alpha_edge, pixel_jitter}. (bilinear/bicubic/scale_odd의 `item_128_159`는 여전히 오답 — 3.0/2.0 선택 잔존.)

### 골든 168건 (`reports/golden_digests.json` 기준)
- Step 1 단독(rows_max=32): **diff 0/168**.
- rows_max=64 추가: **diff 1/168 — `corrupt/bilinear/character_32_292` 10×7 → 33×33 (정답으로 개선)**. 기존 정답 변동 0.

### 속도 (Stage A, 합성 256/512/1024px, 3회 중앙값)
| px | 전 | 후 |
|---|---|---|
| 256 | 220–262 ms | 241 ms |
| 512 | 466–508 ms | 469 ms |
| 1024 | 1306–1476 ms | 1447 ms |
→ 측정 잡음 범위. 회귀 없음.
- rows_max=128로 올리는 변형도 시험: calibration 동일 274·272, 골든 개선 1건 유지, 1024px 중앙값 1.56 s(+10%). **64가 비용 대비 최적.**

---

## Step 2 — coarse top3 → top5 (기각)

- **가설**: 진단에서 (b) 스코어 역전 31축 중 19축이 coarse top3 게이트에서 탈락, 그중 6축이 순위 3~5에 있었다.
- **변경 시도**: `coarse[:3]` → `coarse[:5]`.
- **결과 (calibration)**: official 272→272, strict 270→270 — **변동 0**. 구제 0, 역행 0.
  - pitch가 바뀐 케이스 8건은 모두 오답→오답 (예: `scale_odd/character_32_275` 34→25(오답), `bicubic/character_128_091` 64→48).
  - 이유: 게이트에 새로 들어온 6축은 세부 4항 재채점에서도 t4에 져 순위가 그대로였다.
- **골든 168**: diff 5/168 — `corrupt/{bilinear,bicubic}/{character_32_292,background_32_496,background_16_224}`. 모두 **기존 오답 → 다른 오답**(정답 파괴 없음; 예: bilinear/character_32_292 10×7→10×13, 둘 다 정답 32×32 아님).
- **속도**: 1024px 최소 1.42→1.54 s, 중앙값 1.68→2.28 s (**+36%**).
- **판정**: **기각(rollback)**. 개선 0에 골든 변동과 36% 비용 → 가치 없음.

---

## Step 3 — 비정수 후보 게이트 완화 (기각)

### 시도 ① `ff_flt[:1]` → `ff_flt[:3]` + 피크의 /2,/3,/4 약수 후보
- 근거: `scale_odd`의 6.3대 피치가 FFT 서브빈에서 25.19/12.62 같은 배수로만 보이는 케이스(tile 16~64, background 48/64)가 있다.
- 결과: calibration official 272 (변동 0), **strict 269 (−1: `bicubic/tile_16_139` y 6.0 → 5.8353)**.
- 원인: 배수 25.19/4 = 6.298은 기존 정수 약수 후보 25→12(±0.35 게이트) 옆에 붙지만, 정밀 재채점에서 6.0 대신 5.835를 고른다(기존 후보 6.0이 더 좋게). 게이트 조건 `any(|cand−m|≤0.35 for m in merged)`가 6.0에도 걸어 6.298을 추가하지만, 6.0과 6.298이 동시에 풀에 있고 6.298이 이긴다.

### 시도 ② 위 + 기존 후보의 약수 체인과의 근접(±0.35)도 허용
- 결과: calibration official **267 (−5)**, strict 267. **역행**.
- 원인: 약수 체인 근접 허용이 엉뚱한 비정수를 대거 넣어 후보 순위를 밀어냈다.
- **`scale_odd` 구제 0** (양 시도 모두). scale_odd의 (a) 후보 누락은 FFT 비정수 피크 부재가 근본 원인 — `ff_flt`에 6.3 근처 피크가 안 뜬다(16/32/64px tile·background).
- **판정**: **기각(rollback)**. 원인 규명만 기록하고 후보 생성 변경을 남기지 않는다.

---

## Step 4 — `term4` 복잡도 페널티 재설계 (채택)

### 원인 (Step 0 진단)
- `term4 = −0.5 · log2(n²) / log2(256²)` — 후보가 쪼개는 셀 수 n이 적을수록(굵은 피치) 보너스.
- (c)앨리어싱 54축 중 4항 분해 가능한 32축에서:
  - **굵게(배수) 쪽 13축**: t1+t2+t3만 보면 정답이 **12/13** 우세 — **t4가 그중 10축을 뒤집는다**(t4가 선택지에 −0.12~−0.25 유리).
  - **가늘게(약수) 쪽 19축**: t1~t3에서 이미 선택지가 19/19 우세 — t2 표본·0/0 결함 쪽(Step 1에서 일부 해소).

### 변경 (`gridlock/grid_recover.py`)
```python
T4_SCALE = 0.9
term4 = -0.5 * T4_SCALE * math.log2(max(1, n) * max(1, n)) / math.log2(256.0 * 256.0)
```
- 스캔(calibration, Step 1 위): `T4_SCALE` 0.5 → 4축 손실, 0.6 → 4, 0.65/0.7 → 3, 0.75 → 2, 0.8 → 1, 0.85 → 1, **0.9 → 0 손실·2 구제**, 0.95 → 0 손실·1 구제, 1.0 → 0.
- 0.5배에서 official 279·strict 277이었으나 `alpha_blend_checker/character_128_091`·`bicubic/item_16_071`·`bicubic/tile_16_139`·`gaussian_noise/background_48_751` 4건 손실 → 역행 불가 규칙 위반. **0.9를 최대 무손실 지점으로 채택**.

### 결과 (calibration 320, Step 1 위 누적)
| | official | strict |
|---|---|---|
| Step 1 | 272/320 (85.00%) | 270/320 (84.4%) |
| **Step 1+4** | **274/320 (85.62%)** (+2) | **272/320 (85.0%)** (+2) |

카테고리별 누적 전/후 (Step 1 → Step 1+4, 변동 커테고리만):
| 카테고리 | official | strict |
|---|---|---|
| scale_odd | 5→**6** (+1) | 3→**4** (+1) |
| bilinear | 5→**6** (+1) | 5→**6** (+1) |
| 나머지 14개 | 변동 없음 | 변동 없음 |
- 구제: `scale_odd/item_64_887`, `bilinear/tile_48_683`. **역행 0. `clean_nearest` 20/20 유지.**

### 골든 168건 (누적 diff **2/168**)
| 케이스 | 전 | 후 | 성격 |
|---|---|---|---|
| `corrupt/bilinear/character_32_292` | 10×7 (오답) | **33×33 (정답)** | 오답 → 정답 개선 |
| `corrupt/bicubic/character_32_292` | 17×17 (오답) | 10×13 (오답) | 오답 → 다른 오답 |
- **기존 정답 케이스 변동 0.** `reports/golden_digests.json` 갱신, `check_golden.py --check` **0 diff (168/168)**.
- SPEC_AMENDMENTS `## v0.5.0` 절에 사유·전/후 근거 기록.

### 속도
연산량 동일 — 256/512/1024px 측정 변동 범위 내(중앙값 241 / 469 / 1447 ms).

---

## 최종 검증 — `split=evaluation` 1회 측정 (`reports/gate_a2_eval.json`)

| 지표 | v0.4.5 | **v0.5.0** |
|---|---|---|
| **Gate A1** clean_nearest grid_exact | 8/8 (1.000) | **8/8 (1.000)** — Hard Gate 유지 |
| **Gate A2** 16카테고리 평균 grid_exact | 0.875 | **0.8828** |
| aligned_accuracy 평균 (보조) | — | 0.7395 |

카테고리별 grid_exact (분모 8):
| 카테고리 | 통과/8 | 비율 | v0.4.5 대비 |
|---|---|---|---|
| clean_nearest | 8/8 | 1.000 | = |
| phase_offset | 8/8 | 1.000 | = |
| jpeg_q90 | 8/8 | 1.000 | = |
| jpeg_q60 | 8/8 | 1.000 | = |
| gaussian_blur | 8/8 | 1.000 | = |
| salt_pepper | 8/8 | 1.000 | = |
| palette_reduce | 8/8 | 1.000 | = |
| contrast_saturation | 8/8 | 1.000 | = |
| alpha_blend_checker | 8/8 | 1.000 | = |
| alpha_blend_solid | 8/8 | 1.000 | = |
| mixed_alpha_edge | 8/8 | 1.000 | = |
| pixel_jitter | 8/8 | 1.000 | = |
| gaussian_noise | 7/8 | 0.875 | = |
| bilinear | 5/8 | 0.625 | +1 (4/8) |
| scale_odd | 3/8 | 0.375 | = |
| bicubic | 2/8 | 0.250 | = |
- **역행 카테고리 0.**

## 최종 검증 (기타)
- 전체 `pytest`: **247 passed, 6 skipped** (신규 `tests/test_v050.py` 5건 포함). skip 6건은 playwright 미설치로 건너뛴 E2E 테스트이며, playwright 설치 후 해당 6건을 돌리면 5 passed · 1건(`test_v042.py::test_e2e_frame_candidates_and_auto_sync`)은 동시 실행 시 타이밍 플레이크로 실패, 단독 재실행 시 1 passed.
- `check_golden.py --check`: **168 cases, 0 diff**.
- `check_licenses.py`: 0 copyleft.
- `check_version.py`: 0.5.0 단일 소스 일치.
- 1024px Stage A: 예산 <2.0 s 유지. 1024px 초과 6초 예산 가드(`E_HIGH_RES_SNAP`) 경로 무변경.

## 신규 테스트 (`tests/test_v050.py`, 5건)
1. `test_uniform_foreground_term2_is_neutral` — `item_128_159` clean_nearest → 6.0 / 128×128 (term2 0/0 회귀).
2. `test_clean_nearest_gate_stays_full_on_calibration` — calibration clean_nearest 전수 exact (Gate A1).
3. `test_t4_scale_is_reduced_and_bounded` — `T4_SCALE=0.9` (0<·<1).
4. `test_t4_scale_keeps_scale_odd_and_bilinear_gains` — Step 4 구제 2케이스 유지 (굵은 피치 앨리어싱 억제).
5. `test_coarse_sample_rows_are_64` — coarse 표본 64행 고정.

## 원자료
- `~/workspace/v050_ablation/` — `baseline.json`, `step1.json`, `step1c.json`(rows_max=128), `step1d.json`(rows_max=64), `step2.json`, `step3.json`, `step3b.json`, `step4.json`(T4 0.5), `step4_09.json`(최종), 골든 스냅샷·diff, `speed.py`, `measure_par.py`.
- `~/workspace/v050_step0_diag/` — Step 0 진단 원자료.
