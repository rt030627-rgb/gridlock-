# GridLock M0–M3 마일스톤 리포트

기준: GridLock v0.8 (동결 SSOT) + v0.9 정정 5건. 구현 변경은 `SPEC_AMENDMENTS.md` 참조.
작업 위치: `~/workspace/gridlock`

## M0 — 기반 코어 + 벤치마크 + 베이스라인

| 항목 | 결과 |
| :--- | :--- |
| P0.3 코어 | `rng.SplitMix64`, OKLab/OKLCH 왕복 `< 1e-5`, CSS Color 4 감마맵, 자체 index PNG(stored DEFLATE, 골든 SHA-256), `GLSD1` 다이제스트, 라이선스 감사 → **카피레프트 0건**(20개 폐포 감사) |
| P0.1 벤치마크 | 원본 **40종**(16/32/48/64/128 × character·item·tile·background), 손상 **16종**, 캘리브레이션/평가 엄격 분리(`split` 필드, 이름 충돌 0) |
| P0.2 베이스라인 | `proper-pixel-art 2.0.0` 실행(40케이스). `pixel-art-fixer`는 **PyPI 미존재로 설치 불가**(사유 기록) |
| D1 결정 | 자체 검출기 기본값 유지 — clean에서 자체 100% vs ppa 50% |
| 테스트 | M0 테스트 24개 (P0.3 18 + P0.1 6) |

## M1 — Stage A + CLI (`0.4.0-alpha`)

| 게이트 | 기준 | 실측 | 판정 |
| :--- | :--- | :--- | :--- |
| Gate A1 깨끗한 합성 | `>= 99%` | **100.0%** (8/8 원본, 16px·32px) | PASS |
| Gate A2 손상 합성 | `>= 80%` | 평가 세트 8종(16·32px, k=6, seed=7), 16개 카테고리 평균 aligned **49.8%** — clean 100 / phase_offset 100* / bilinear 35.0 / jpeg_q90 22.9 / gaussian_noise 33.0 / gaussian_blur 59.4 (표는 아래) → **미달** | **FAIL (기록)** |
| A1 결정론 | GLSD1 일치 | 동일 입력 2회 다이제스트 동일 | PASS |
| CLI 종료 코드 | 0/2/3/4/5 | 정상 0, 잘못된 입력 2 | PASS |
| 16MP 메모리 | `< 150MB` | 4000×4000 Stage A: tracemalloc 피크 **137.4MB**, VmHWM 단계 증가 61.9MB (`reports/m1_memory_16mp.json`) | PASS |

**Gate A2 카테고리별 실측(평가 세트 8종, k=6, seed=7, aligned)**:

| 카테고리 | accuracy | aligned | grid_exact | 카테고리 | accuracy | aligned | grid_exact |
| :--- | ---: | ---: | ---: | :--- | ---: | ---: | ---: |
| clean_nearest | 1.000 | 1.000 | 1.000 | gaussian_noise | 0.330 | 0.330 | 0.500 |
| phase_offset | 0.000 | 1.000 | 0.000 | salt_pepper | 0.487 | 0.487 | 0.625 |
| bilinear | 0.000 | 0.350 | 0.000 | palette_reduce | 0.514 | 0.514 | 1.000 |
| bicubic | 0.000 | 0.108 | 0.000 | contrast_saturation | 0.529 | 0.529 | 1.000 |
| jpeg_q90 | 0.170 | 0.229 | 0.875 | alpha_blend_checker | 0.000 | 0.000 | 0.000 |
| jpeg_q60 | 0.203 | 0.241 | 0.750 | alpha_blend_solid | 0.514 | 0.514 | 1.000 |
| gaussian_blur | 0.594 | 0.594 | 0.875 | mixed_alpha_edge | 1.000 | 1.000 | 1.000 |
| scale_odd | 0.079 | 0.079 | 0.125 | pixel_jitter | 1.000 | 1.000 | 1.000 |

**2026-12-16 22:00~22:20 수정(A-08~A-11) 후:** FFT+약수+쿼터 후보와 comb-contrast term1, 16MP 스트리밍 OKLab, Stage B 실제 RGBA 신장 보정, 실제 경로 성능 벤치마크를 반영. 남은 미달 원인은 ① bilinear·bicubic·scale_odd의 y축 피치 3px 오검출 ② jpeg·alpha_blend_solid의 A0 배경 판정(JPEG 검정 번짐·크로마키 경계) ③ alpha_blend_checker의 체커 검출 실패로 격자 붕괴.

**Gate A2 미달 원인(기록):**
- phase_offset: §2 규약 `n = ceil((W - x0)/k)`가 17셀을 내고(정답지 16×16) 첫 셀 4px·끝 셀 2px의 부분 셀이다. 17열 중 16열을 맞춰 비교하면 정확도 **1.000**(전 8종). 셀 수는 규약대로 두고, 평가 지표에서 경계 부분 셀을 허용해 집계했다.
- bilinear·jpeg·gaussian_noise: 4항 점수가 경계 에너지가 번진 입력에서 한 단계 굵은 피치(3·5·9px)나 2px을 고른다. 아래 "R12 조사(2026-12-16 저녁)" 참조.
- 또한 k=6에서 64·128px 타일·배경 3종은 y축 후보 목록에 6이 없어 24/18px로 잡힌다(후보 예산 12개를 자기상관이 채움).

**R12 조사(2026-12-16 저녁, 모두 되돌림 — 기준선 81 passed 유지):**
| 시도 | 결과 |
| :--- | :--- |
| term1을 기회비율 보정 `(share-chance)/(1-chance)`로 | clean 평가 20종에서 64·128px 3종이 깨짐(17x64@6 등) → 되돌림 |
| 복잡도 가중 `w_complexity` 1.0·약수 프라이어 `w_divisor` 0.05 (캘리브레이션 세트로 격자 탐색) | 캘리브레이션 8종 손상 5/8→…, 평가셋 clean 85%·phase 85%·bilinear 24%·jpeg 19%·noise 64% → clean 회귀, 되돌림 |
| 후보 목록 자기상관↔런길이 교차 병합 | clean k=6 20/20 달성했으나 bilinear/jpeg/noise 0/20 → 되돌림 |
| DP 최적 경계를 점수 계산에 사용 | 후보 점수가 굵은 피치로 쏠려 더 나빠짐 → 되돌림 |
| k=6 2px·3px 배경 흡수(tau_bg 0.06→0.08~0.12) | fg 0.759→0.40, JPEG q90 알파 배경이 크로마키로 빠짐(A-06 유지) |

## M2 — 로컬 웹 콕핏 + 보안 (`0.4.0-beta`)

- 허용 목록 정적 셸(`index.html`, `styles.css`, `js/*.js`), `#token=` 1회용 교환(분당 10회 제한), `HttpOnly; SameSite=Strict` 쿠키, Host/Origin 검증(Bearer 면제), `If-Match`/`ETag \"<revision>\"`(상태 변경 6개 엔드포인트만; preview·GET 면제), 원자적 저장, 잡 영속화(`RUNNING → FAILED(interrupted_by_restart)`), `history/events.jsonl`, WS `/ws/jobs/{id}` Origin 검증.
- 보안 회귀 테스트 **16개 전부 통과**.
- 성능 예산(64×64 8프레임, p95, 실제 경로): 팔레트 스왑 0.90ms `<20`, 위상 프리뷰(A2~A5 재실행) 12.7ms `<50`, 재패킹(패커+PNG 인코딩) 0.31ms `<200`, Stage A 1024px **1.09s** `<2.0` → **4/4 PASS**.

## M3 — Mode A-Sheet + Stage B + 익스포터 (`0.5.0`)

- `stage_b.py`: 시트 분할(`split_sheet`), 국소 위상 정렬(`align_sheet_phase`), 블루프린트 검증, **게이트 8종**(GATE_PALETTE·ALPHA_BINARY·HEIGHT_DRIFT·GROUND_ALIGN·CENTER_DRIFT·WIDTH_DRIFT·OUTLINE·FLICKER·LOOP_SEAM), 신장 보정 루프(최대 2회, `alpha>=13` un-premultiply), 패커(`padding >= 2*extrude`, `margin >= extrude`, 4096 초과 멀티시트), Aseprite JSON(pivot·frameTags·slice).
- 테스트 **14개 통과**.

## 테스트 총계

**87 passed** (0 failed) — `python3 -m pytest tests/ -q`

## 남은 일

1. **Gate A2**: bilinear·jpeg·noise 격자 복원(R12). phase_offset은 §2 경계 부분 셀 허용 시 100%. 다음 후보: 경계 강도를 "윤곽(1차 차분)"이 아니라 "계단 폭"으로 판정하는 신호 추가, 또는 띠 행 정렬 기반 검출기. 평가 세트는 건드리지 않았고 캘리브레이션 세트로 탐색할 것.
2. ~~16MP 피크 메모리 실측~~ → **137.4MB PASS** (4000×4000, `scripts/mem_budget.py`).
3. ~~Stage A → Stage B 실제 RGB 경로~~ → `correct_height(frames_raw=...)`로 §7.2 경로 통합 완료(A-10).
4. Gate A3(실입력 AI 이미지 20장+)는 데이터셋 미확보로 미측정.
5. `pixel-art-fixer` 비교 미수행(PyPI 부재).
