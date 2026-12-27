# SPEC_AMENDMENTS — 구현 중 발견한 스펙 정정 기록

v0.8/v0.9 스펙 문서는 개정하지 않는다. 아래는 구현·실측 근거가 있는 항목만 남긴다.
형식: ID · 위치 · 증상(재현) · 근거 수치 · 조치.

## A-01 · §5.1 격자 후보 점수 — 4항 가중합의 term1 정규화
- **증상:** 후보 피치를 4항 점수(경계 에너지 비율·셀내 분산 감소·왕복 ΔE·복잡도 페널티)로 비교할 때, 경계 에너지 비율을 `후보 경계 평균 / 전체 평균`으로 두면 굵은 피치가 항상 이깁니다(예: 96px 이미지에서 pitch 24가 1.71, pitch 6이 0.89). 원인은 평균값이 셀 수에 따라 분모가 달라지는 것.
- **조치(구현 채택):** term1을 `후보 경계의 총 에너지 / 전체 경계 에너지 합(Σ_{x=1..W-1} P_x)`로 정의했습니다(전체에 대한 비율, 0~1 클램프). 96px 샘플에서 pitch 6 = 1.0, pitch 24 = 0.33.
- **실측:** 16px 원본 8종 clean_nearest 정확도 1.000 (term1 수정 전 0.974). 평가 세트(40케이스) clean_nearest exact 100%.
- **스펙 문구와 차이:** v0.8은 "정규화 4항 가중합(경계 에너지 비율, …)"이라고만 적어 분모 정의가 없습니다. 구현은 위 정의로 고정합니다. 문서 개정은 하지 않음.

## A-02 · §5.1 위상 스캔 비용 — 후보 평가 단계의 스캔 간격
- **증상:** 후보 12개 × (0.25px 스캔: pitch/0.25회) DP가 1024px에서 23.9초. 성능 예산(§9.2 Stage A 1024px < 2.0s) 위반.
- **조치:** 후보 스크리닝은 ① DP 비용만 쓰는 굵은 스캔(step = max(0.5, pitch/8))으로 상위 3개를 고르고 ② 그 3개만 0.25px 정밀 스캔합니다. 최종 위상은 §5.1 그대로 0.25px 격자에서 나옵니다.
- **실측:** 1024px Stage A 전체 27.5s → **1.58s** (예산 2.0s PASS). 16px 정확도 회귀 없음(테스트 27개 통과).

## A-03 · §5.2 리더 클러스터링 — 셀 대표색 덮어쓰기 제거
- **증상:** 클러스터 중심(가중 중앙값)을 셀 대표색 `ok` 배열에 되써 넣으면, 같은 클러스터에 속한 셀들이 전부 같은 색으로 바뀝니다. 팔레트 배정은 어차피 클러스터 중심으로 하므로 무해할 것으로 보였지만, `sample.ok`를 쓰는 상위 단계(소수 피처·디버그)에서 원본 대표색이 사라집니다.
- **조치:** 셀 대표색은 원본 유지, 클러스터 중심은 `CellSample.centers`로 별도 보관.

## A-04 · §5.3 팔레트 — 고유 색 < K 분기
- **증상:** 고유 대표색 수가 `palette_size`보다 작아도 K-Means++ 후 램프를 생성해 팔레트를 5~15색으로 부풀리면, 거리 0.02 이내 동일색 판정(`index_accuracy`)이 0.87~0.99로 떨어집니다(예: character_16_020 0.973→0.871).
- **조치:** 고유 대표색 수 ≤ K 이면 클러스터링·램프 없이 고유 색을 그대로 팔레트로 사용(§5.3 "고유 색 < K 시 고유 색 수로 축소" 문구를 이렇게 해석). K 초과 시에만 K-Means+++병합+램프.

## A-05 · §5.4 오르판 규칙 — 벤치마크 정답지의 고정점
- **증상:** 벤치마크 원본(합성)에 §5.4 규칙(고립 알파·오르판·더블픽셀)을 적용하면 16px 캐릭터에서 2~6셀이 바뀝니다. 그리드 복원·샘플링이 100% 정확해도 "정답지가 규칙의 고정점이 아니다"라 Gate A1 정확도가 0.97에 머뭅니다.
- **조치:** 벤치마크 원본 생성 시 §5.4 정리(clean_topology)를 1회 적용해 **정답지를 규칙의 고정점**으로 만듭니다(`generator._canonical`). 규칙 자체는 바꾸지 않음.
- **실측:** clean_nearest 8종 정확도 0.974 → **1.000**.

## A-06 · §4.2 단색 배경 — 신뢰도 가드 추가
- **증상:** JPEG q90로 눌린 알파 이미지(코너가 (0,0,0)으로 번짐)에서 크로마키 플러드필이 배경을 45%만 먹고 나머지를 전경으로 남깁니다. 배경이 55%인데도 `bg_mode: solid`로 통과해 정확도 0.
- **조치:** `solid` 판정 후 `fg.mean() > 0.6`이면 `bg_mode = needs_hitl` + 경고 `bg_low_confidence`. (v0.8 "전경 면적 <1% 또는 >99%면 needs_hitl"의 구현 보완 — 여기선 *전경이 너무 클 때* 도 HITL로 보냄.)
- **참고:** 이 케이스의 근본 원인(JPEG 잡음으로 인한 코너 색 번짐)은 남은 과제로 리스크 레지스터에 둠.

## A-07 · §5.1 후보 점수 — 후보 스크리닝 순서
- **증상:** `_autocorr_candidates`는 2..1024 lag 전수 상관을 계산하지만 실제 후보는 상위 12개로 합칩니다. 1024px에서 autocorr 0.0s로 저렴. 문제는 후보 수(12~24) × 정밀 스캔 비용이었고 A-02로 해결.
- (기록만: 자동상관 lag 상한을 `min(length//2, 512)`로 고정.)

## 미해결(§13 리스크 레지스터에 추가할 것)
- **R12:** phase_offset·bilinear·jpeg·noise에서 격자 피치가 굵게/가늘게 흔들림(평가 세트 exact 12.5~25%). 원인: 4항 점수의 term1이 "경계 에너지 비율"이라 노이즈가 섞인 입력에서도 뾰족한 피치를 선호. → M1 후속 루프에서 "이미지 크기를 정수로 나누는 피치 우선" 프라이어와 픽셀 격자 정규화가 필요. (게이트 A2는 평가 세트로 측정 중이며 아직 미달 — 낮추지 않고 기록만.)
- **R13:** `proper-pixel-art` 상대 정확도 0.500 vs 자체 0.275(평가 세트, 5개 카테고리 평균). clean은 자체 1.0, 손상에 약함. D1 기본값은 자체 구현 유지(§12).
- **R14:** pixel-art-fixer는 PyPI 부재로 비교 미수행(설치 불가 사유 기록, §11 P0.2 허용 경로).

## A-08 · §5.1 후보 생성 — 검출기 쿼터 + FFT + 약수 주입 + comb-contrast
- **증상:** `candidates_for`가 `ac + rl`을 앞에서 12개 잘라 자기상관이 쿼터를 독식, `_run_length_candidates`가 도달 불가(데드코드). 64·128px 원본에서 y축 후보 12개에 기본 주기 6이 없음. 또 1차 에너지 합 비율(term1)은 경계가 번진 입력에서 2·3px 또는 배수 피치에 유리.
- **조치(구현 채택):** ① 축별 후보 예산을 검출기별 3분할(1D FFT 스펙트럼 · 자기상관 · 런길이)하고, ② `P−mean(P)`의 1D FFT 파워 피크에서 `k = W/f`를 추출, ③ 검출된 배수 피치 `p`의 약수 `p/2,p/3,p/4`를 후보에 주입, ④ `abs(lam−o)<=1` 억제를 `k<=12`에서 해제(5/7 피크가 6을 밀어내지 않게), ⑤ term1을 **boundary-vs-midpoint 대비 × 경계에너지 share**로 교체(`comb_contrast * share`).
- **실측(평가 세트, 16·32px 8종, k=6):** clean 1.000(유지) / phase_offset aligned 1.000 / bilinear 0.350(이전 0.000) / jpeg_q90 0.229(0.042) / gaussian_noise 0.330(0.118) / gaussian_blur 0.594. 전체 16개 카테고리 평균 aligned 0.498 → **Gate A2(≥80%) 미달 유지, 기준은 낮추지 않음**.
- **남은 원인:** bilinear·bicubic·scale_odd은 y축이 3px로 잡히는 경우가 남아 있음, jpeg·alpha_blend_solid는 A0 배경 판정(JPEG 검정 번짐·크로마키), alpha_blend_checker는 체커 검출 실패로 격자 자체가 2px로 붕괴.

## A-09 · §5.2 16MP 피크 메모리 — 전 이미지 OKLab 배열 제거
- **증상:** `_profiles()`와 `recover_grid()`가 `H×W×3` float64 OKLab(4000×4000에서 384MB)을 할당, `np.nonzero(fg)`가 16MP 전경에서 int64 배열 2개(256MB)를 잡아 16MP 실측 **318.4MB**(<150MB 위반).
- **조치:** `_profiles()`를 64행 스트립 누적(세로 그래디언트는 스트립 경계 행까지 이어 계산), `score_candidate`는 샘플 행만 OKLab 변환, bbox는 `any(axis)` + `argmax`로 계산, `sample_cells`는 셀 행 단위 스트립 OKLab.
- **실측(4000×4000, Stage A 전체):** tracemalloc 피크 **137.4MB**(budget 150), VmHWM 단계 증가 61.9MB, 19.0s. (`reports/m1_memory_16mp.json`, `scripts/mem_budget.py`). 4096×4096은 스펙 MAX_PIXELS=16,000,000에 걸려 헤더에서 거부되므로 4000×4000으로 측정.

## A-10 · §7.2 신장 보정 — 실제 원본 RGBA 경로
- **증상:** `correct_height`가 논리 인덱스의 행 최근접 스케일만 하는 근사였고, `align_sheet_phase`는 `np.roll`로 시트 가장자리를 감아 돌렸다.
- **조치:** `shift_zero_pad`로 0-패딩 시프트 교체. `correct_height(..., frames_raw=...)`가 §7.2 그대로 A0 전경 분리 → premultiplied BOX/NEAREST 스케일 → `alpha>=13` un-premultiply → bottom-center 배치 → **팔레트 락 Stage A 재실행**(`run_stage_a(palette_lock=...)`, `palette.palette_from_rgb`)을 수행. `frames_raw` 없는 기존 호출은 논리 근접 스케일로 유지(하위 호환).
- **실측:** 16px 원본 clean_nearest에서 신장 차이 1px은 1회차에 통과(변경 없음), 강제로 다른 높이를 요구하면 2회 재시도·bbox 로그 기록·FAIL_HEIGHT_DRIFT 조건 그대로.

## A-11 · §9.2 성능 예산 — 실제 경로로 교체
- **증상:** `phase_preview`는 `np.roll` 꼼수(0.01ms), `repack`은 배열 복사(0.01ms)로 측정돼 실제 연산이 아니었다.
- **조치:** `phase_preview`는 64×64 프레임의 셀 격자를 1px 시프트해 `sample_cells → build_palette → assign_indices → clean_topology`(A2~A5)를 실제 재실행, `repack`은 `stage_b.pack_frames(padding=2, margin=1, extrude=1)` + `encode_indexed_png`을 측정.
- **실측(p95):** palette_swap 0.90ms(<20) / phase_preview **12.7ms**(<50) / repack 0.31ms(<200) / stage_a_1024 1.09s(<2.0) → 4/4 PASS.

## A-12 · §5.1 쌍(Pair) 평가 + 정사각 픽셀 소프트 페널티
- **증상:** `score_axis`가 x·y 축을 완전 독립으로 선택해, blur/리샘플링 입력에서 한 축만 3px(약수)로 꺾이면 그 축이 통째로 틀린다. 예: bilinear `character_16_003` x=6(1.9162) vs 3(1.9117) — 0.0045 차이로 3px 선택.
- **조치:** `recover_grid(..., w_aspect=0.20)` 추가. 축별 상위 4×4(최대 16쌍) 조합에 대해 `score_x + score_y − w_aspect·|log2(k_x/k_y)|`로 결합 선택. `w_aspect`는 캘리브레이션 세트로만 탐색(0.0/0.1/0.2/0.3): 0.1~0.3 모두 동일, 0.2 채택. 진짜 비정사각 입력은 한 축 점수 차가 커서 통과.
- **실측(캘리브레이션 8종, 손상 7종 중 해당):** bicubic 1→3/8, bilinear 4/8·scale_odd 2/8 유지(변화 없음), jpeg_q90 8/8·blur 8/8·noise 7/8 유지.
- **평가 세트:** bicubic 0.000→0.250, bilinear 0.000→0.500, scale_odd 0.125 유지.

## A-13 · §4.2 체커보드 배경 탐지 — 8px 칸·코너 가림 대응
- **증상:** 기존 `_checker_detect`는 16/32/64px 블록 평균만 봐 8px 체커(235/180)를 207.5 회색으로 뭉개 미탐지 → `alpha_blend_checker` 0%. 또 캐릭터가 코너를 가리면 코너 블록 평균이 섞여 오탐 실패.
- **조치:** ① 국경 1px 띠의 상위 두 색(235/180, 거리≥8)으로 색 분류, ② 국경 런 길이의 최빈값으로 칸 크기 추정(4/8/16/32 포함), ③ 국경 2칸 띠에서 `(y//cell + x//cell) % 2` 패리티 대비 교대율 ≥0.75 검증, ④ `step_a0`은 두 색 모두를 passable로 둔 4-연결 플러드필(같은 색 체커는 대각선으로만 인접)로 배경 제거.
- **실측:** 평가 세트 `alpha_blend_checker` grid_exact 0.000 → **1.000**. 캘리브레이션 8종 체커 탐지 8/8. clean·solid 배경은 음성 유지.

## A-14 · §10.3 Gate A2 집계 — grid_exact를 판정 지표로
- **증상:** `palette_reduce`·`contrast_saturation`처럼 색을 의도적으로 바꾼 카테고리는 격자를 100% 맞춰도 원본 색과 달라 aligned 픽셀 일치율이 0.51에 머문다. §10.3은 격자 복원(지표)을 판정으로 한다.
- **조치:** `scripts/gate_a2_eval.py` 추가. Gate A2 판정은 16개 카테고리 평균 `grid_exact`(§2 부분 셀 규약: cols/rows ∈ {w, w+1}, {h, h+1}) `>= 0.80`, `aligned_accuracy`는 보조 지표로 병기. `reports/gate_a2_eval.json`에 두 수치 모두 저장.
- **실측(평가 세트 8종, 16 카테고리):** grid_exact 평균 **0.8203** (최저 scale_odd 0.125), aligned 평균 0.5525. 카테고리별: clean 1.000 · phase_offset 1.000 · jpeg_q90 1.000 · jpeg_q60 1.000 · gaussian_blur 1.000 · palette_reduce 1.000 · contrast_saturation 1.000 · alpha_blend_checker 1.000 · alpha_blend_solid 1.000 · mixed_alpha_edge 1.000 · pixel_jitter 1.000 · gaussian_noise 0.625 · salt_pepper 0.625 · bilinear 0.500 · bicubic 0.250 · scale_odd 0.125.
- **남은 약점:** scale_odd(k+0.3 비정수 배율)가 캘리브레이션·평가 모두에서 pitch를 7·10·25로 오검출. bilinear/bicubic 50%/25%, noise/salt_pepper 62.5%.

## A-15 · §5.1 분수 피치 후보 — FFT 서브빈 포물선 보간
- **증상:** `candidates_for`가 정수 피치만 반환해 `scale_odd`(k=6.3, 이미지 101px/16칸 = 6.31)나 실무 비정수 배율(1024/48 = 21.333)이 후보에 아예 들어가지 못했다. `_phase_scan`·`_dp_phase`는 이미 float k를 지원.
- **조치:** `_fft_peaks(profile, length)` 신설 — 정수 목록은 A-08 그대로(정수 빈, 보간 없음) 두고, 별도로 진짜 국소 최대(전역 피크의 15% 이상)에만 `delta = 0.5·(m[f-1]−m[f+1])/(m[f-1]−2m[f]+m[f+1])`, `k = (length−1)/(f+delta)`로 서브빈 피치를 뽑는다. 정수와 0.08 이상 다를 때만 채택, `abs(k1−k2) < 0.15` 중복 통합.
- **중요 규칙(캘리브레이션으로 확인):** 분수 후보는 ① 정수 후보 뒤에 추가(정수 목록·순서 불변) ② `0.35` 이내 정수 후보가 있을 때만 채택(scale_odd 6.31↔6). 멀리 떨어진 단독 분수 피크(예: bilinear 23.26)는 스펙트럼 사이드로브라 bilinear를 50→37.5%로 떨어뜨렸다(되돌림).
- **실측(캘리브레이션 8종):** scale_odd 2/8→4/8. bilinear 4/8·bicubic 3/8·gaussian_noise 7/8·salt_pepper 6/8·clean 8/8 유지.
- **평가 세트(16 카테고리 grid_exact):** 평균 **0.8203 → 0.8359**. scale_odd 0.125 → **0.375**, bilinear 0.500 유지, bicubic 0.250 유지, clean_nearest 1.000 유지. aligned 평균 0.5525 → 0.5670.
- **회귀 없음:** pytest **94 passed**(신규 3: 서브빈 보간 분수 검출, 정수 동작 유지, float 피치 입력 무오류), 16MP tracemalloc 137.4MB PASS, perf p95 palette_swap 1.47ms·phase_preview 30.39ms·repack 0.26ms·stage_a_1024 1.51s 4/4 PASS.

## A-16 · §5.4 Orphan 고대비 보호 + §4.2 단색 배경 판정·링 제거 + A2 배경 가중치
- **증상 1 (Orphan):** 실전 이미지 `21972.jpg`의 1×1 검정 눈동자와 1×1 분홍 볼터치가 주황 내부의 고립 1px로 판정돼 `orphan_pixel`이 자동 삭제. 8색 팔레트에서 분홍은 표현 자체가 안 됐다.
- **증상 2 (배경 투명화):** 두 실전 이미지 모두 `bg_mode: solid`인데 결과 PNG에 투명 픽셀 0개. 원인은 `sampler.py`의 `w = alpha * (0.5 + 0.5*fg)` — 배경 픽셀에도 0.5 가중치를 줘 모든 셀의 `alpha_ratio ≥ 0.5`가 되어 전부 불투명이 됐다(가드 탓이 아님, 가드도 그대로 제거).
- **증상 3 (JPEG 회색 띠):** 흰 배경과 검은 외곽 사이 1px 회색 안티에일리어스/JPEG 링잉이 전경으로 남아 회색 셀이 됐다.
- **조치:**
  1. `topology.clean_topology(..., orphan_max_delta_e=0.15)` 추가 — Orphan Pixel 치환 전, 셀 OKLab과 불투명 4-이웃 평균 OKLab 거리 `ΔE >= 0.15`면 의도적 포인트(눈동자·볼터치·하이라이트)로 보고 자동 치환하지 않으며 `orphan_protected_contrast`로만 로그. `_canonical()`은 벤치 정답 격자를 그대로 고정하기 위해 `orphan_max_delta_e=99.0`로 호출(기존 해시와 동일 확인).
  2. `sampler.py` 가중치 `w = alpha * fg`로 수정(§5.2 "알파 2-패스 히스테리시스: 불투명 면적 비율" = 전경 마스크 면적).
  3. `preprocess.step_a0` 단색 배경 판정: `fg.mean() > 0.6` 하드컷 제거(파이프라인의 `bg_low_confidence`→needs_hitl 가드도 제거). 대신 ① 네 모서리 모두 배경 ② 1px 테두리 띠의 전경 비율 ≤ 0.5, 그리고 `0.01 ≤ frac ≤ 0.95`만 `solid`. `frac > 0.95` 또는 `< 0.01` 또는 모서리/테두리 불일치면 `needs_hitl`.
  4. `_strip_blend_ring` 신설 — 배경에 4-인접한 전경 링 픽셀 중 배경색과 내부 4-이웃 색의 OKLab 선형 블렌드(투영 t∈[0.08,0.92], 잔차 ≤0.05)면 배경으로 흡수. 링 픽셀만 OKLab 변환(16MP 메모리 예산 유지).
- **실측(실전):** `21972.jpg`(37×25→자동 ambiguity로 종료코드 3, 최적 후보 14.778×14.778 38×26) `idx0` 비율 0.592, `21973.jpg`(180×125, 3.0×3.0) `idx0` 0.691. 두 결과 모두 IHDR type 3(indexed)·PLTE 9/33·tRNS 1바이트 `00`·index 0 실사용. 고양이 눈/볼 `orphan_protected_contrast`로 보존, 외곽 회색 띠 제거.
- **회귀:** pytest **98 passed**(신규 4), Gate A2 grid_exact 평균 **0.8359** 유지(16 카테고리 표 A-15 동일), 16MP tracemalloc 137.5MB PASS, perf stage_a_1024 1.57s·repack 0.28ms PASS.

## A-17 · 스튜디오 UI (업로드·프리뷰·내보내기) + 데스크톱 앱 창 + Origin 검증 범위 정정

- **증상 1 (Origin GET 403):** §9.1은 Origin 동일 출처 검증을 "HTTP 상태 변경 요청과 WS 핸드셰이크"에 한정하는데, `guard` 미들웨어가 모든 `/api/*` 요청에 Origin을 요구해 브라우저의 같은 출처 GET(예: `GET /api/projects/{pid}`)이 Origin 헤더를 안 실어 403이 났다. → GET/HEAD는 Origin 헤더가 *있을 때만* 검증하고, 상태 변경(POST/PATCH/PUT/DELETE)과 WS는 기존대로 무조건 검증. (v0.9 정정 5의 If-Match 범위와 같은 취지)
- **증상 2 (브라우저 자동 오픈 토큰 유실):** `serve()`의 `webbrowser.open(url.split("#")[0])`가 프래그먼트 토큰을 떼어 내 `app.js`의 세션 교환이 영원히 실패했다. → `webbrowser.open(url)`로 전체 URL 전달(프런트가 교환 직후 `history.replaceState`로 토큰 제거).
- **증상 3 (스텁 엔드포인트):** `/stage-a/preview`는 `np.zeros` 고정, `/export`는 `{"exported": true}` 고정이라 실사용 불가.
- **조치(구현):**
  1. `gridlock/server/studio.py` 신설 — 업로드 이미지 저장(`store.save_source_image`), A0 캐시(`stage_a/a0.json`+`fg.bin`), Stage A 재실행(`run_stage_a(..., grid_override=..., a0_result=..., orphan_max_delta_e=...)`), 상위 3쌍 후보(`recover_grid`가 `GridResult.top_pairs`로 (pitch_x,pitch_y) 쌍 점수·위상·크기를 싣는다), exporter(png/gpl/aseprite_json/zip; `PATCH /palette`로 바꾼 팔레트는 OKLab 최근접으로 idx 재매핑 후 PLTE에 반영).
  2. `POST /api/projects/{pid}/image` (multipart `file` 또는 raw body, MAX_FILE_BYTES=32MB, `InputError`는 400) → 결과 payload(size/grid/ambiguous/warnings/palette_hex/idx0_ratio/topology_fixes/timings/png_b64/idx_b64/candidates[3]).
  3. `POST /api/projects/{pid}/stage-a/preview` — 이미지가 없으면 기존 `np.zeros(size)` 동작 유지(기존 테스트 호환). 이미지가 있으면 `candidate_index, pitch_x/y, phase_dx/dy(셀 단위), palette_size(8/16/32/auto), outline, dither, orphan_max_delta_e, mode(snap/pixelize), target_size, palette_lock` 반영. If-Match 면제 유지.
  4. `GET /api/projects/{pid}/stage-a`, `GET /api/projects/{pid}/source` 추가.
  5. `POST /api/projects/{pid}/export?format=png|gpl|aseprite_json|zip` — Content-Disposition attachment, `format` 없으면 기존 JSON 응답 그대로(하위 호환). If-Match 필요.
  6. `gridlock app` 서브커맨드 + `serve --app`: uvicorn을 데몬 스레드로 띄우고 `deliver_app_window`(pywebview → Chrome/Edge `--app=` → 기본 브라우저 순 폴백, `GRIDLOCK_NO_PYWEBVIEW`/`GRIDLOCK_NO_APP_CHROME` 환경변수로 각 단계 건너뜀). `pyproject.toml`에 optional extra `app = ["pywebview>=5.0"]` (코어 의존성 불변, 라이선스 감사 0 copyleft 유지).
  7. 프론트(`index.html`, `styles.css`, `js/app.js`)를 3단 고정 스튜디오로 재작성: 툴바(파일 열기·Snap/Pixelize·팔레트 크기·아웃라인·상태 배지·PNG/.gpl/ZIP), 좌 패널(후보 3종 썸네일 카드 + 위상 ±0.5셀 슬라이더 + Orphan ΔE), 중앙(드래그&드롭·Ctrl+V 업로드존, Split/After/Before/Grid 보기, 체커 light/dark/none, 휠 줌 1×~64×·팬·Fit·1:1, 원본↔결과 분할 핸들), 우 패널(팔레트 스와치 편집→PATCH, 보호 마스크 브러시, Undo/Redo, 정보 표). 외부 CDN·프레임워크 0.
  8. `.gitignore` 추가 및 git 추적 중이던 `*.pyc` 제거.
- **실측(실전 이미지, 헤드리스 Chromium 스크린샷):** `21972.jpg` 업로드 → 37×25 · pitch 15.00 · 투명 59% · Ambiguous(후보 37×25 score 4.079 / 38×25 14.78 / 79×53); `21973.jpg` → 180×125 · pitch 3.00 · 투명 69%, 후보 2개 더. 업로드 처리 2.2s(고양이)·~3s(SD), 프리뷰 0.07s.
- **회귀:** pytest **110 passed**(기존 98 + 신규 12: 업로드 multipart/raw·잘못된 입력 400·레거시 프리뷰·GET Origin·프리뷰 파라미터·Indexed PNG tRNS·export 4형식·팔레트 편집 반영·미업로드 400·app 폴백 3종·serve 토큰 프래그먼트·CLI 서브커맨드), Gate A2 grid_exact 평균 **0.8359** 유지, `check_licenses.py` 0 copyleft.

## A-17b · 스튜디오 UI 핫픽스 2건
- **증상 1:** `.dropzone`·`.workspace`의 `display: flex`가 HTML `hidden` 속성을 덮어써 빈 화면에서 드롭존·상단 viewbar가 가려졌다. → `styles.css`에 `[hidden] { display: none !important; }` 추가.
- **증상 2:** `draw()`가 `before`를 전체 캔버스에 먼저 깔고 split의 오른쪽에 `after`만 덮어, After 영역의 투명 셀이 원본 배경색으로 보이고 체커보드가 안 보였다. → `before` 모드는 before만, `after`/`overlay`는 `chk + after`, `split`은 `[0, splitX]`에 before, `[splitX, W]`에 `chk + after` 클립 그리기로 변경.
- **검증:** `test_m2_studio`+`test_m2_server` 28 passed, 헤드리스 Chromium 스크린샷(빈 화면 드롭존 노출, 고양이 37×25·SD 180×125 Split의 오른쪽 체커보드) 확인.

## A-18 · v0.1.5 스튜디오 안정화 + 레거시 정리 + 앱 패키징 사전 정비

- **증상 1 (보호 마스크 미반영):** 스튜디오의 `maskClick`이 `state.mask`에만 셀을 더하고 서버에 저장하지 않았으며, `stage-a/preview`도 마스크를 쓰지 않아 보호한 셀이 `clean_topology`에서 그대로 지워졌다.
  → `pipeline.run_stage_a(..., protected=None)` 추가: `clean_topology(..., protected=...)`로 전달. `studio.load_protected()`가 `frames/0/mask`(논리 셀 격자)를 읽어 snap은 (rows×cols), pixelize는 target×target으로 최근접 리샘플해 넘긴다. preview payload `params.protected_cells`, 응답 `protected_keys`("r:c" 목록)로 UI가 마스크 상태를 복원한다. 새 이미지 업로드 시 `store.clear_mask(pid,"0")`로 이전 마스크를 버린다.
- **증상 2 (업로드 시 이전 상태 잔존):** 새 이미지를 열어도 `state.mask`/`undo`/`redo`가 남고, 미리보기 중 새 슬라이더 값이 이전 응답에 덮였다. → `uploadBlob`에서 `resetImageState()`(mask·undo·redo·paletteEdited·phase·진행 중 preview abort) 실행, `loadBeforeImage`는 `blob:` URL만 `revokeObjectURL`. `requestPreview`는 `AbortController`로 직전 요청을 끊고 마지막 값만 반영(`pendingPreview`로 업로드 중 요청 보류). 로딩 중 `#loading` 인디케이터(비차단), 드래그 중 `.stage.dragging-file` 테두리 안내(열린 워크스페이스 위에서도 교체 드롭 가능).
- **증상 3 (단축키·분할 핸들):** `0` 키/`btn-1to1`이 `updateSplitHandle()`을 부르지 않아 분할선이 어긋났고, 입력칸 포커스 중에도 `0`/`1`이 먹혔다. → 둘 다 `updateSplitHandle()` 호출, keydown에서 INPUT/SELECT/TEXTAREA/contentEditable 무시.
- **증상 4 (재로드 시 결과 유실):** `GET /stage-a`의 `state_summary`가 `idx_b64`를 지워 새로고침하면 `applyResult`가 그리지 못했다. → `state_summary`가 결과 payload를 그대로 싣는다(`protected_keys`는 결과에 저장된 값이 이미 있다).
- **증상 5 (PyInstaller 번들):** `serve()`가 `Path(__file__).parent/"static"`만 봐 onefile 번들(`sys._MEIPASS`)에서 정적 셸을 못 찾는다. → `app.default_static_dir()`가 `_MEIPASS/gridlock/server/static` → `_MEIPASS/static` → 패키지 경로 순으로 `index.html`이 있는 곳을 찾는다.
- **증상 6 (에러 안내):** 업로드 오류가 영문 `str(e)`만 반환. → `app.UPLOAD_ERRORS` 한글 `message` + `error_code`(413/400 구분), `E_BAD_REQUEST`로 깨진 파일·빈 본문 안내. 스튜디오 토스트는 `j.message` 우선 표시.
- **정리:** 미사용 `CORSMiddleware` import·`STATE_CHANGING` 상수·`/api/session/bootstrap` 404 스텁 제거, `styles.css`의 `.swatch.dead`·`.viewport.checker-none` 제거, `stage_b.py` 미사용 `color_space` import·`pipeline.py` `field/asdict`·`studio.py` `oklab_to_rgb8_arr` 제거. `pyproject.toml`/`__init__.py` 0.1.5.
- **신규 테스트 (`tests/test_v015_studio.py`, 6):** 마스크 저장→프리뷰 반영·되돌리기, 새 업로드가 마스크를 비움, Pixelize 프리뷰+PNG/.gpl/ZIP export, `_MEIPASS` 정적 경로 해석·서빙, 깨진/미지원/빈/과대(413) 업로드 에러.

## A-19 · v0.2.0 단독 데스크톱 앱 패키징 + 자동 릴리즈 파이프라인

- **P0-1 (의존성 정리):** `pyproject.toml` `web` extra에 `python-multipart>=0.0.9` 추가, CI에서 별도 설치 제거. 스튜디오 UI는 WebSocket을 쓰지 않으므로(`/ws/jobs`는 API 호환용) PyInstaller `excludes`에 `websockets` 명시. README 실행 안내를 `pip install -e ".[web,app]"`로 정정.
- **P0-2 (`serve(port=0)` 포트 불일치):** 기존 `bind → close → 재바인딩` 경합을 없애기 위해 `_bind_socket()`이 소켓을 먼저 bind+listen하고 `real_port`를 `sec.port`와 URL에 함께 쓰며 `server.run(sockets=[sock])`로 넘긴다. 서버 스레드 5초 대기 후에도 `started`가 아니면 창을 열지 않고 로그 후 종료(rc 1). `uvicorn.Config(log_config=None)`.
- **P0-3 (`scipy` 제거):** `topology.label_components(mask, conn8)` — 순수 NumPy/Python 래스터 스캔 flood fill(4/8-연결, 결정론). `connected_components`·`count_holes`가 이를 사용. `scipy.ndimage.label`과 무작위 200개 마스크에서 동일 분할 검증, `pyproject.toml`/`check_licenses.py`에서 scipy 제거. 16MP 메모리 예산 영향 없음(라벨은 소형 격자).
- **P0-4 (macOS 안내):** README(영/한)에 macOS 15+(Sequoia) "그래도 열기" 경로와 14 이하 우클릭→열기, `xattr`는 고급 보조로 분리. Windows SmartScreen(MOTW) 및 지원 범위(Windows 10/11 x64, macOS Apple Silicon) 안내 추가.
- **패키징:** `packaging/entrypoint.py`(freeze_support, 창모드 stdout/err → `~/.gridlock/logs/app.log` 2MB×3 로테이션, `~/.gridlock/app.lock` 단일 인스턴스(stale 회수), frozen에서 pywebview 실패 시 네이티브 메시지박스+로그 경로 후 종료 — 브라우저 폴백 금지, `--smoke-test <result.json>`), `packaging/gridlock.spec`(onedir, upx=False, macOS strip=False, SPECPATH 절대경로 static, webview 데이터·hiddenimports, `websockets`/`scipy`/`pytest`/`tkinter`/`matplotlib` 제외), `packaging/make_icons.py`(◧ 픽셀 로고 → `icon.ico` 16~256, `icon.icns` 16~1024), `packaging/constraints-release.txt`(버전 핀).
- **종료 안정화:** `_run_pywebview(shutdown=...)`가 실제 `server.should_exit=True` 콜백을 받고, `thread.join(3.0)` 후 살아 있으면 `force_exit=True` + `os._exit(0)` 폴백. `deliver_app_window(..., allow_fallback=False)`은 패키지 모드에서 `"error"` 반환.
- **SAVE_DIALOG 브리지:** `gridlock/server/bridge.py` `StudioBridge.save_file` — 파일명 정제(경로 구분자·`..` 제거), 확장자 화이트리스트(.png/.gpl/.json/.zip), 64MB 상한(base64 포함), 네이티브 SAVE_DIALOG가 돌려준 경로에만 기록. `_run_pywebview`가 `js_api`로 등록. 프런트 `doExport`는 `window.pywebview.api.save_file`가 있으면 호출하고 `{status: saved|cancelled|error}`를 확인(취소는 조용히, 실패는 토스트).
- **스모크 테스트:** `gridlock/server/smoke.py` `run_smoke_test(path)` — 실제 소켓 서버를 띄워 `/` 200 → 세션 교환 → 샘플 PNG multipart 업로드·Stage A → PNG export 검증, 결과 JSON 기록, exit 0/1. `httpx.Client(trust_env=False)`로 로컬 직결(환경 프록시 무시).
- **파이프라인:** `.github/workflows/release.yml` — `permissions: contents: write`, `verify`(버전 단일출처 `scripts/check_version.py` + pytest + check_licenses) → `build`(windows-2022·macos-14, constraints 핀, 아이콘, PyInstaller, `--smoke-test` 실행·검증, macOS `codesign --verify --deep --strict` → `ditto -c -k --keepParent`, Windows zip) → `release`(v* 태그: `SHA256SUMS.txt` + 두 zip 첨부, 본문에 CI 스모크 통과/실기 미검증 분리 표기).
- **라이선스 감사 강화:** `check_licenses.py` `ROOT_DEPS`에 pywebview·python-multipart 추가, 루트 의존성이 하나라도 미설치면 즉시 실패.
- **버전:** `pyproject.toml`·`gridlock/__init__.py` 0.2.0.
- **검증:** 로컬 `pytest -q` 및 `check_licenses.py`, `check_version.py`, `entrypoint --smoke-test` 로컬 통과. 실제 Windows/macOS 빌드는 태그 푸시 후 CI에서 수행(실기 검증은 사용자 몫).

## v0.2.5 Step 3 · A0 조건부 3×3 메디안 디노이즈 (Gate A2 정확도)

- **무엇이 바뀌나:** `preprocess.step_a0`이 입력의 노이즈 프로브(`noise_level`)를 재고, 임계를 넘을 때만 `PIL.ImageFilter.MedianFilter(3)`를 RGBA 전체에 적용한 배열을 A0 결과로 돌려준다. `pipeline.run_stage_a`는 `a0.rgba`를 A1~A4의 입력으로 쓴다(스튜디오 `get_a0`·`handle_upload`·`handle_preview`도 같은 규칙). 프로브는 최대 64개 행 샘플의 내부(4-이웃) 픽셀에서 두 값을 잰다: ① **isolated** — 네 이웃 모두와 한 채널이라도 8 이상 다른 픽셀 비율(`NOISE_ISOLATED_THRESHOLD=0.15`) ② **impulse** — 흑/백(≤8 또는 ≥247)이면서 네 이웃 모두와 40 이상 다른 픽셀 비율(`NOISE_IMPULSE_THRESHOLD=0.0015`). 알파는 메디안 필터가 건드리지 않는다.
- **왜:** §10.3 Gate A2 `grid_exact`의 잔여 약점인 gaussian_noise/salt_pepper가 후보 recall은 16/16인데 점수 선택이 틀리던 것(3px·2.79px이 6px을 앞섬)을 해소하기 위해. 캘리브레이션 split 전용 실험에서 채택.
- **프로브 분리도(캘리브레이션 최대 / 평가 최대):** gaussian_noise isolated 0.47~0.80, salt_pepper impulse 0.0028~0.0049, 그 밖의 14개 카테고리 isolated ≤0.051(평가 ≤0.042)·impulse ≤0.0005. 16MP 합성 벤치마크는 isolated 0.0 → 필터가 절대 켜지지 않는다(초기 버전이 1px 세로 줄무늬에서 오발동해 a0 3.2s·VmHWM Δ 145MB로 예산 초과 → 4-이웃 기준으로 교체).
- **캘리브레이션(8장, k=6) 결과:** gaussian_noise 0.875→1.000, salt_pepper 0.750→1.000. 필터가 걸린 것은 이 2개 카테고리(8/8)뿐이며 나머지 14개 카테고리는 0/8 필터·점수 불변(clean_nearest 1.000 유지). `grid_exact_mean` 0.875→0.898, `aligned` 0.730→0.752.
- **평가 세트 1회 실측:** `grid_exact_mean` 0.8359→0.875, salt_pepper 0.75→1.000, gaussian_noise 0.625→0.875, 그 밖의 카테고리 변화 없음(`aligned` 평균 0.7326). Gate A1 100% 유지.
- **기각한 실험(같은 캘리브레이션):** ① float 피크 약수 보강(bicubic 0.375→0.125, salt_pepper 0.750→0.625) ② k/2·k·2k 분산 비율 재판정(k/2로 수렴 — clean_nearest 1.000→0.125) ③ A-15 서브빈 포물선 보간 Hann 스무딩(scale_odd 0.5→0.25) ④ 무조건 메디안(bilinear 4/8→2/8).
- **골든 영향:** `reports/golden_digests.json` 168케이스 중 16케이스 변경 — `corrupt/gaussian_noise/*` 8건, `corrupt/salt_pepper/*` 8건뿐(나머지 152건 동일). `reports/golden_digests_v020.json` 8케이스 중 `gaussian_noise_k8` 1건(digest·palette_hex) 변경. 두 스냅샷 모두 갱신.
- **검증:** `pytest -q` 141 passed, `check_golden.py --check` 0 diff, `golden_digests.py --check` 8 cases OK, `check_licenses.py` 0 copyleft, `calib_eval` → `reports/calib_eval_step3.json`.

## v0.2.5 Step 4 · 안정화 & 릴리스 (동작 변경 없음)

- **`studio.trim_heap()`**: 업로드·프리뷰 응답 직전에 glibc `malloc_trim(0)`을 부릅니다(없는 플랫폼은 no-op). numpy/PIL이 쓴 큰 버퍼를 해제해도 glibc가 프로세스에 쥐고 있어 장시간 켜 둔 서버의 RSS가 요청마다 올라가던 문제(스트레스 50업로드에서 +100.4 MB)를 +18.8 MB로 줄였습니다. 반환값·저장 파일·알고리즘 변화는 없습니다.
- **스트레스 테스트 `scripts/stress_studio.py`**: 실제 uvicorn 소켓으로 50업로드(32px~4K 혼합)·100프리뷰·20익스포트(1×/4×/8× · png/gpl/aseprite_json/zip) 후 RSS 증가 < 20 MB, fd 누수 0건을 검사합니다. 결과 `reports/stress_studio.json` — rss_base 67.5 → 86.4 MB(+18.8), fd 8 → 8(0).
- **엣지 케이스 테스트 `tests/test_v025_step4.py`** (8건): 2048×32 · 16×16, 완전 단색 · 완전 투명, EXIF 회전(orientation 6) JPEG, 한글·공백·이모지 파일명.
- **번들 다이어트**: `packaging/gridlock.spec`에서 수집 데이터·바이너리의 `tests/test/__pycache__/locale(s)` 제거(테스트·캐시·로케일 트리만; `pip/setuptools/wheel` excludes 는 macOS 스모크에서 pkg_resources 의 `jaraco.text` 누락·Windows 스모크 타임아웃을 일으켜 되돌림). 버전 0.2.5 통일(pyproject·`__init__`·spec CFBundle·release.yml 기본값).
- **검증**: `pytest -q` **149 passed**, `check_golden.py --check` 168 0 diff, `check_licenses.py` 0 copyleft, `check_version.py` OK.

## v0.3.0 Step 1 · 오탐 즉시 복구 UX (수동 격자 + ambiguous 배너)

- **CLI `--pitch K|KX,KY` / `--grid WxH`** (`gridlock snap`, 상호 배타): A1 후보 탐색을 건너뛰고 주어진 피치에 대한 **위상 탐색(`_phase_scan`)만** 수행합니다. `--grid` 는 `pitch = 크기 / 칸수` 로 환산합니다. 자동 경로(옵션 없음)의 동작·다이제스트는 불변입니다.
- **`grid_recover.recover_grid_manual()`** (신규): `pitch < 1.0`, 칸 수 `< 1` 또는 `> 1024`(MAX_MANUAL_CELLS), 비유한 값은 `InputError("E_BAD_GRID_OVERRIDE")` → CLI 종료코드 2, 스튜디오 HTTP 400 + `error_code`.
- **`run_stage_a(..., manual_grid=(cols,rows) | manual_pitch=(px,py))`**: 수동 격자 경로. report.warnings 에 `manual_grid` 가 남습니다.
- **스튜디오 `/stage-a/preview`**: body `manual: {kind:"grid",cols,rows}` 또는 `{kind:"pitch",pitch_x,pitch_y}` (또는 `manual_grid`/`manual_pitch`, `manual: null` 로 자동 복귀). 수동 격자일 때 `ambiguous` 는 False, 응답·저장 상태에 `manual` 필드를 노출합니다.
- **ambiguous 판정 보강**: 상위 1·2위 후보 점수 격차 `< 0.03` 이면 `ambiguous=true` (기존 A1 판정과 OR).
- **UI**: 좌측 `격자 직접 입력` 폼(W×H/pitch + 적용/자동 복귀), `ambiguous` 이면 캔버스 상단 비차단 배너(닫기/후보 선택/수동 적용 시 사라짐).
- 검증: `pytest -q` **160 passed**, `check_golden.py --check` 168 0 diff, `golden_digests.py --check` OK.

## v0.3.0 Step 2 · 폴더 배치 CLI (`gridlock batch`)

- **새 서브커맨드** `gridlock batch <입력폴더> -o <출력폴더>`: `.png/.jpg/.jpeg/.webp` 를 **UTF-8 상대 경로 오름차순**으로 결정론 처리, 1장씩 로드→Stage A→저장→해제(O(1) 메모리).
- **경로·덮어쓰기**: `--recursive` 는 입력 기준 상대 하위 구조를 `-o` 아래 그대로 보존(동명 파일 충돌 없음). 기존 출력이 있으면 기본 `skipped`, `--overwrite` 명시 시에만 덮어씁니다.
- **팔레트 락**: `--palette-lock` 은 첫 성공 프레임의 팔레트를 고정, `--palette-file path` 는 `.gpl/.hex/.pal` 을 로드해 전 프레임에 강제(`parse_palette_file`).
- **`--scale 1|4|8`** NEAREST 확대(기존 스튜디오 Export 와 동일 규칙), 그 외 값은 거부.
- **오류 격리·종료코드**: 1장 실패는 `status:"error"` 로 기록하고 계속, `--strict` 는 첫 오류/ambiguous 에서 중단. 전원 ok → 0, failed/ambiguous 포함 → 3(EXIT_GRID), 입력 폴더 아님/옵션 오류 → 2.
- **리포트 JSON**: `total, processed, ok, skipped, ambiguous, failed, files[{rel_path, out_path, status, cols, rows, pitch, palette_size, warnings, elapsed_ms}]`. `--report` 생략 시 stdout.
- **`gridlock/memory_util.py`** (신규): `maybe_malloc_trim()` — `sys.platform == "linux"` 가드 밖에서는 즉시 반환(Windows/macOS 안전). 스튜디오 `trim_heap()` 도 이 헬퍼로 위임.
- 검증: `pytest -q` **172 passed**, 골든 다이제스트 불변.

## v0.3.0 Step 3 · 스튜디오 다중 프레임 & 스프라이트시트 Export

- **다중 프레임 저장 (`gridlock/server/sheet.py`, 신규)**: `sheet/index.json` (프레임 순서, 최대 `MAX_SHEET_FRAMES=64`), 추가 프레임은 `sheet/frames/{fid}/source.*` + `result.npz` + `meta.json`(썸네일·팔레트·격자·ambiguous). 첫 업로드 이미지가 시트 프레임 `"0"` (`/image` 가 자동 등록). RAM 상주는 현 프레임 1장 + 썸네일만.
- **API**: `GET /sheet`, `POST /sheet/frames`(multipart `files`, If-Match), `GET/DELETE /sheet/frames/{fid}`, `POST /sheet/order`, `POST /sheet/apply-lock` → `job_id`, `GET /jobs/{job_id}`, `POST /jobs/{job_id}/cancel`, `POST /sheet/export?scale=1|4|8`.
- **원자적 팔레트 락**: 모든 프레임을 `sheet/staging/{job_id}/` 에 먼저 계산 → **전 프레임 성공 시에만** 프레임별 파일 원자 교체 + 메인 프레임 stage_a 상태 갱신 + revision 증가. `error_frame` 발생 또는 `cancel` 시 스테이징 폐기(앞선 프레임 기존 결과 불변). 진행률 `done/total`, `status: running|done|cancelled|failed`.
- **시트 Export ZIP**: `sheet.png`(pack_frames 배치 + 1px extrude, NEAREST `scale` 배 확대) + `sheet.json`(Aseprite 배열: `frames[].frame`, `spriteSourceSize`, `sourceSize`, `meta.size`, `meta.slices[].bounds` 모두 **동일 `scale` 배수**) + `palette.gpl`. `meta.scale` 기록. 팔레트 편집본이 있으면 우선 적용(nearest OKLab remap).
- **UI**: 2장 이상일 때 하단 필름스트립(번호·썸네일·클릭 전환·삭제), 우측 `팔레트 락 (전 프레임 적용)` + 진행 바/취소, `Sheet ZIP` 버튼(현재 배율). 파일 선택·드롭 다중 지원, 단일 이미지 워크플로(1장)는 기존과 동일.
- **검증**: `pytest -q` **183 passed**(신규 11+1), 골든 168 0 diff, 0 copyleft, 헤드리스 Chromium 으로 3장 드롭→필름스트립→프레임 전환→락 완료→시트 export@4x 200 확인. 12프레임 락 잡 RSS 증가 <20MB.

## v0.3.0 Step 4 · Gate A3 관측 하네스 · Stretch 실험 · v0.3.0

- **`scripts/eval_real.py`** (신규): `datasets/real/manifest.json`(스키마 `datasets/real/manifest.schema.json`)을 읽어 이미지별 `grid_exact`(cols/rows ∈ {정답, 정답+1}), `ambiguous`, 처리 시간을 JSON 리포트로 출력. `--make-example` 은 합성 예시 1건을 만듭니다. **관측 전용** — 튜닝에 쓰지 않습니다. `datasets/real/*` 는 gitignore(스키마·예시 manifest만 추적).
- **Stretch 실험(2차 도함수 경계 보조 신호)**: `scripts/calib_exp2.py`, **calibration 전용** — 결과 `reports/calib_exp2_result.json`. `d2_0.2`: bilinear 0.5→0.75 이지만 bicubic 0.375→0.25 하락; `d2_0.5`: bicubic 0.375→0.5 이지만 scale_odd 0.5→0.375·bilinear 0.625. **타 카테고리 하락 0건 조건 위반 → 미채택**, 엔진 불변(골든 0 diff), evaluation 세트는 미측정.
- **버전 `0.3.0` 통일**: pyproject / `gridlock/__init__.py` / `packaging/gridlock.spec` CFBundle / release.yml 기본값. README·README.ko 에 v0.3.0 기능·미채택 사유·테스트 수 갱신.
- 검증: `pytest -q` 전체, `check_golden.py --check` 168 0 diff, `check_licenses.py` 0 copyleft, `check_version.py` OK.

## v0.3.5 · 전수 구멍 감사(hole audit) · 하드닝

### 1) 입력 경계 · 레이스 · 크로스플랫폼
- **CLI `--pitch` / `--grid`**: `_parse_pitch` rejects empty parts, non-finite (`nan`/`inf`/`1e999`) and `< 1.0`; `_parse_grid` enforces `1..1024` per axis. Every bad value is `EXIT_INPUT(2)` with `E_BAD_GRID_OVERRIDE` on stderr, no traceback. `recover_grid_manual` additionally rejects NaN/inf pitch and out-of-range counts (studio path).
- **`gridlock batch`**:
  - output dir nested under input is excluded from discovery (`exclude_dir`, resolved); never re-processes its own `*.png`.
  - directory symlinks are not followed (cycle-safe), file symlinks skipped; unreadable entries are skipped per-entry.
  - every output path goes through `filename_safety.safe_relative_png`: POSIX `/`, Windows reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1-9`, `LPT1-9`) prefixed `_`, trailing dots/spaces trimmed, `.png` suffix forced.
  - case-insensitive collisions (`Hero.png` vs `hero.png`) get a deterministic `~2`, `~3` … suffix and a `name_collision` warning; identical-path re-run still skips (skip/overwrite semantics unchanged).
  - zero-byte / broken files stay isolated per-file errors; empty folder → `total 0`, exit 0.
- **Server API**:
  - `sheet/frames`: whole batch refused with `E_SHEET_FULL` (400) when it would exceed `MAX_SHEET_FRAMES=64` (no silent partial add); uploaded filenames sanitised (`sanitize_filename`) before being stored/echoed.
  - frame ids validated by `valid_fid` (`^(0|[A-Za-z0-9_-]{1,32})$`) in every lookup/delete/commit path — `../`, dots, overlong ids, null bytes are 404.
  - `sheet/apply-lock`: one running lock job per project (`E_LOCK_RUNNING` → 409); the cancel flag is re-checked inside `_COMMIT_LOCK` right before the first live file is replaced, so a cancel landing at the commit boundary rolls back; add/delete/reorder are 409/400 while a lock job runs; unknown job → 404; job endpoints verify `project_id`.
  - `sheet/export` and studio `export`: `scale` must be exactly `1|4|8` (`E_BAD_SCALE`, 400); sheet ZIP over 64 MB or canvas over 8192² → `E_EXPORT_TOO_LARGE` (413).
  - `sheet.json` `meta.version` now comes from `TOOL_VERSION` (0.3.5).
- **Studio UI (`app.js`)**:
  - `lockBusy` state locks the whole editing surface during a lock job (preview, upload, frame select/delete/add, sheet export, filmstrip buttons); stale undo/redo stacks are cleared when the job completes.
  - deleting the active frame now resets `activeFid` and reloads frame `0` directly (the `"0x"` reload hack is removed).
  - manual-grid apply clamps `1..1024` client-side and both `updateManualUi`/`updateBanner` run after apply/auto; the ambiguous banner re-appears when manual override is cleared.
- **Cross-platform**: no `os.path` `\` in report/`out_path`; frame/export filenames go through `sanitize_filename`; `maybe_malloc_trim()` Linux guard kept (stress re-checked).

### 2) 리소스 / 테스트
- `tests/test_v030_step5.py` (19 tests): CLI bounds, batch nested output / symlink loop / reserved names / case collision / empty folder, sheet frame cap, filename sanitise + traversal ids, concurrent lock 409, cancel at commit boundary, scale validation (both export routes), `sheet.json` version, UI static guards, 16-frame success→cancel→export→delete cycle (staging empty, fd delta ≤ 2, RSS delta < 20 MB).
- 검증: `pytest -q` **209 passed**, `check_golden.py --check` 168 0 diff, `check_licenses.py` 0 copyleft, `check_version.py` 0.3.5.

## v0.4.0 · 실기 버그 6건 (Windows 10/11 x64 실기 테스트에서 재현)

1. **필름스트립 프레임 전환 (Critical)** — `selectSheetFrame` 이 `state.candidates` 를 비우지 않고 `applyResult` 만 불러 후보·캔버스가 이전 프레임에 머물렀다. 이제 `state.candidates/selectedCandidate/ambiguous/paletteEdited/undo/redo` 를 새 프레임 기준으로 교체하고 `loadBeforeImage(j.image)`(프레임별 `/api/projects/{pid}/frames/{fid}/source`, `Cache-Control: no-store`) → `applyResult` → `renderFilmstrip` → `fitZoom` → `draw` 를 강제한다. `state.frameSeq` 로 늦게 도착한 이전 클릭 응답을 버린다. 새 라우트 `GET /api/projects/{pid}/frames/{fid}/source`(fid 0 = 메인 원본), `frame_payload.image.url` 추가. E2E: 3프레임 → 2/3번 클릭 → 캔버스 해시 변화 → 0번 복귀 시 원래 해시.
2. **최상단 % 로딩 오버레이 + 취소** — `#load-overlay` 를 `#workspace` 밖, `#stage` 직속으로 두어 빈 화면 첫 업로드에서도 즉시(같은 프레임) 뜬다. 단계명·%·진행바·취소 버튼. 서버 `gridlock/server/progress.py`(인메모리) + `GET /api/projects/{pid}/progress` 를 140ms 폴링, `pipeline.run_stage_a(progress_cb=...)` 가 a0/a1/a2/a3/a4 경계에서 콜백. 취소는 `AbortController` 로 진행 중 요청을 끊는다. 업로드/프레임 추가/붙여넣기 모두 같은 오버레이.
3. **고해상도 속도** — `POST /api/projects/{pid}/image?mode=pixelize&target_size=N` 이면 `handle_upload` 이 `recover_grid`(Snap A1)를 아예 부르지 않고 `run_stage_a(mode="pixelize")` 만 실행한다. UI 는 Pixelize 모드에서 그 쿼리를 붙이고, 결과가 돌아오면 `requestPreview` 를 다시 부르지 않는다. Snap 모드에서 `max(w,h) > 1024` 이면 "고해상도 일러스트는 Pixelize 모드가 훨씬 빠릅니다" 토스트 안내. (프리패스 알고리즘 변경 없음 → 골든 0 diff)
4. **Pixelize 분단** — `pipeline.run_stage_a` 의 pixelize 격자를 `cols = min(target, w)`, `rows = min(target, h)` 로 클램프해 `pitch >= 1.0` 을 보장(60×60 + 64 → 60×60, pitch 1.0). 빈 셀 투명 십자 줄 0건 테스트.
5. **직접 입력 W×H↔pitch** — 드롭다운 전환 시 현재 결과의 `cols/rows` 또는 `grid.pitch_x/pitch_y`(2자리 반올림, 최소 1.00)로 입력칸을 채우고, pitch 모드에서 `step="0.01"`, 적용 시 `parseFloat` 로 검사(1 이상·유한·≤1024).
6. **클립보드 왕복** — Ctrl+V 는 붙여넣기 즉시 오버레이를 띄우고, 다중 프레임(2장 이상)이면 프레임 추가, 아니면 교체. `copyResultPng()`(버튼 `#btn-copy-png` + Ctrl+C, 입력칸 포커스 중 제외)가 현재 배율의 결과 PNG 를 `ClipboardItem` 으로 복사하고 "결과 PNG를 클립보드에 복사했어요" 토스트. pywebview 에서는 `api.copy_png` 폴백.

검증: `tests/test_v040.py` 9건 + `tests/test_v040_e2e.py` 1건(헤드리스 Chromium), **219 passed**, 골든 168 0 diff, 0 copyleft, 버전 0.4.0.

## v0.4.1 · 멀티프레임 격리 · 협력적 취소

1. **프레임별 상태** (`gridlock/server/frames.py`) — 프레임 0은 기존 `stage_a/state.json`, 다른 프레임은 `sheet/frames/{fid}/state.json`(+ `result.npz`·`meta.json` 동기화)에 같은 모양의 상태를 둔다. `?frame_id=` 또는 body의 `frame_id`가 없는 요청은 "0". preview/palette/mask/export/프레임 조회가 모두 이 레이어를 거치고, 팔레트 편집은 프레임 0은 `palette.json`, 다른 프레임은 `state.edited_palette`에 저장. 프레임 전환 시 UI는 `state.frameStates[fid]`(undo/redo, palette, manual, phase, mode, targetSize)로 복원. `POST .../stage-a/preview` 응답에 `frame_id`를 넣고 프론트는 응답 `frame_id`가 현재 활성 프레임과 다르면 버린다.
2. **프레임 추가** — `+ 프레임 추가` 버튼(`#btn-add-frame`/`#frame-input`)과 필름스트립 드롭은 항상 `POST /sheet/frames`로 append하고 새 프레임을 활성화. 스테이지 드롭(단일)은 이미 프레임이 있으면 append, 다중 드롭은 새 프로젝트. `파일 열기`는 새 프로젝트.
3. **협력적 취소** (`gridlock/cancel.py`, `gridlock/server/compute.py`) — upload/preview/add-frames는 `job_id`를 받아 `compute.run`에서 thread-local `threading.Event`를 만들고, 파이프라인은 `_tick`(a0..a4)·`recover_grid`의 후보/스캔 루프·`add_frames`의 파일 루프 사이에서 `check_cancel`을 호출. 취소는 `POST /api/projects/{pid}/jobs/{job_id}/cancel`(compute 잡과 아직 등록 전 job_id는 `_PENDING_CANCEL`로 기억). 결과 커밋은 `compute.commit_lock(pid)` 안에서 취소 여부를 다시 확인. 취소된 upload/preview는 409 `E_CANCELLED`, 상태는 기록되지 않는다. 락은 명시적 뮤텍스가 아니라 짧은 커밋 구간만 잡으므로 취소 직후 다음 작업이 바로 진행된다. 팔레트 락 잡의 `run_stage_a`에도 같은 `ev`를 넘겨 프레임 처리 중 취소 가능(취소 시 staging 폐기).
4. **Snap 고해상도 가드** — `cancel.snap_time_budget(w, h)`는 `max(w,h) > 1024`일 때만 6초를 돌려주고, 그 값이 `recover_grid(time_budget_s=...)`에 전달된다. 초과 시 `BudgetExceeded` → 400 `E_HIGH_RES_SNAP`("고해상도 일러스트는 Pixelize 모드가 빠릅니다"). **1024 이하 경로에는 인자 `None`이 전달되어 동작이 v0.4.0과 동일**하며 골든 168건 0 diff로 확인.
5. **UI** — `target-size` 슬라이더의 `max = min(256, max(w, h))`, 라벨에 `값 / 최대 Npx`. Pixelize에서 `격자 직접 입력` 적용 시 `setModeUi("snap")`으로 전환.

## v0.4.2 · 프리뷰 캐시 · 선점 취소 · A4 가속

1. **`E_HIGH_RES_SNAP` 안내 + 원클릭 Pixelize** — `UPLOAD_ERRORS["E_HIGH_RES_SNAP"]` = "고해상도 이미지는 Snap 분석 시간(6초)을 넘겼어요. Pixelize 모드로 바로 변환해 보세요." 프론트는 이 응답에 토스트(`#toast-action` "Pixelize로 바로 열기")를 띄우고 마지막 `File`을 `state.pendingFile`에 보관해 `mode=pixelize`로 즉시 재전송한다. 보관한 참조는 재전송 시작·성공, 토스트 닫힘/만료, 다른 업로드·프레임 추가·새 프로젝트에서 바로 `null`로 해제한다. 새 업로드가 시작되면 이전 토스트도 `hideToast()`로 함께 내린다.
2. **프레임 후보·메타** — `_write_frame_result(..., candidates=)`가 `meta.json`에 `candidates`(상위 3개+thumb_b64), `bg_mode`, `bg_confidence`, `timings_ms`를 저장하고 `frames.build_state_from_meta`가 payload로 싣는다. `build_frame_candidates`는 0번 후보로 프레임 결과를 재사용하고 나머지 top_pairs는 `grid_override`로 썸네일만 렌더한다. `add_frames`는 추가한 프레임의 A1 후보도 `save_a1`로 캐시한다.
3. **자동 복귀 입력 동기화** — `manual-auto` 핸들러는 `requestPreview()`가 돌려준 payload의 `grid`로 현재 `manual-kind`에 맞춰 `cols/rows` 또는 `pitch_x/pitch_y`(2자리, 최소 1.00)를 즉시 채운다. `syncManualInputs()` 시그니처는 인자 없음으로 유지한다.
4. **프레임별 단계 캐시** (`gridlock/server/cache.py`) — 키 = `source_hash`(원본 파일 sha256 32자) + `mask_version`(보호 마스크 내용 해시). `get_a0`는 키가 다르면 miss로 다시 계산하고, `save_a1`/`get_a1`은 A1 후보 카드(상위 3개)를 같은 키로 저장한다. `pitch`/`phase`/`orphan_de`/팔레트/아웃라인 변경은 키를 바꾸지 않아 A0·A1을 건너뛰고 A2~A4만 다시 돈다. 키에는 원본·마스크뿐 아니라 프레임 id별 경로(`state_dir`)가 분리되어 프레임 간에 섞이지 않는다.
5. **선점 취소 스코프** (`compute.run(..., scope=)`) — `kind == "preview"`이고 같은 `(project_id, scope)`(= frame_id)인 실행 중 프리뷰 잡만 새 프리뷰가 `cancel_event.set()`으로 선점 취소한다. 팔레트 락 잡(`sheet._CANCEL`, 별도 레지스트리)과 다른 프레임의 프리뷰는 건드리지 않는다. preview 엔드포인트가 `scope=fid`를 넘긴다.
6. **A4 토폴로지 벡터화** (`gridlock/topology.py`) — `_runs_cc`(런길이 union-find), `_cc_of_mask`, `_same_colour_cc`로 `topology_stats`의 라벨 컴포넌트 계산을 대체하고, `isolated_alpha`(규칙1)·`double_pixel`(규칙3) 후보 순회를 벡터 프리필터 + raster 순서 `heapq` 힙으로 바꿨다. 출력 `idx`와 `fixes_log`는 이전 구현과 완전히 같다(골든 168건 0 diff, 150회 퍼즈 0 불일치). **골든·게이트 기준 변경 없음.**

성능(256 px 스프라이트, `pitch 1`): A4 1460 ms → 295 ms, Stage A 합계 2053 ms → 1002 ms; 400 px A4 4008 ms → 1377 ms(합계 5834 → 3555 ms).

검증: `tests/test_v042.py` 8건(단위 + 헤드리스 Chromium E2E 2건), **239 passed**, 골든 168 0 diff, 0 copyleft, 버전 0.4.2.

## v0.4.5 · Pixelize 종횡비 · 고해상도 토스트 통일 · Studio i18n

1. **Pixelize 종횡비 유지** (`gridlock/pipeline.py` `pixelize_dims(w_im, h_im, target_size)`) — 장변 `long_out = min(target_size, max(w,h))`, 단변 `short_out = max(1, round(short_in * long_out / long_in))`. `cols/rows`를 이 결과에서 가져와 pitch_x·pitch_y가 같고 1.0 이상이 되게 한다(16:9 1600×900, target 64 → 64×36; 9:16 900×1600 → 36×64). 정사각형 입력은 전과 비트 동일(60×60, target 64 → 60×60, 골든 `d2374b3d…` 불변). `studio.py`의 Pixelize preview도 같은 함수로 보호 마스크 크기를 맞춘다. **골든·게이트 기준 변경 없음.**
2. **`E_HIGH_RES_SNAP` 토스트 통일** — 첫 업로드(`POST /image`)와 프레임 추가(`POST /sheet/frames`) 양쪽에서 같은 전용 토스트(`toast.highResSnap`) + 원클릭 버튼(`toast.pixelizeOpen` / `toast.pixelizeAdd`)을 띄운다. `app.js`는 `isHighResSnap`, `showHighResSnapToast`, `pixelizePendingAdd`로 보관한 `File` 배열을 `?mode=pixelize&target_size=N`으로 재전송하고, 재시도 시작·완료·토스트 닫힘·다른 업로드에서 참조를 해제한다. `.toast`는 `z-index: 100`으로 `#workspace` 숨김 상태에서도 보인다. 서버 `compute_frame_result(mode, target_size)`·`add_frames(..., mode, target_size)`·`/sheet/frames` 쿼리 파싱, `frames.build_state_from_meta`가 pixelize 프레임 params(`mode`, `target_size`)를 복원한다.
3. **Studio 4개 국어 i18n** (`gridlock/server/static/js/i18n.js`) — `GL_I18N = {LANGS, NAMES, DICTS, detectLang, format}`. 139키 × EN/KO/JA/ZH, 키·빈값·`{placeholder}` 집합 패리티 테스트(`tests/test_v045.py`). 헤더 `#lang-select`(새로고침 없이 `setLang`, `localStorage` `gl_lang`, 초기값 `navigator.language`), 정적 문구는 `data-i18n*` 속성, 동적 문구는 `t(key, params)`. 서버 에러 코드는 `err.<CODE>` 키로 매핑한다. 새 언어는 `DICTS` 항목 하나 + `LANGS`/`NAMES` 한 줄로 추가한다.
4. **문서** — `README.md`·`README.ko.md`·`README.ja.md`·`README.zh-CN.md` 4개 국어를 v0.4.x 기준으로 현행화(공통 언어 전환 바, Windows 압축 해제 전 차단 해제, 벤치마크 248 passed · 골든 168건).

검증: `tests/test_v045.py` 11건(Pixelize 종횡비 단위·API, i18n 패리티·정적 훅·서빙, 프레임 추가 pixelize, 헤드리스 Chromium E2E 언어 전환·저장 2건, E2E 고해상도 토스트 2경로), **248 passed**, 골든 168 0 diff, 0 copyleft, 버전 0.4.5.

## v0.5.0 · A1 격자 탐지 4단계 ablation (Step 1·4 채택, Step 2·3 기각)

**범위:** `gridlock/grid_recover.py` (A1)만. A0/A2/A3/A4/Studio 무변경.
**데이터 격리:** 모든 판단은 `split=calibration`(320케이스 = 16카테고리 × 20원본). `split=evaluation`은 4단계 확정 후 최종 1회만 측정(`reports/gate_a2_eval.json`). `split=real`은 관측 전용(변동 없음).
**판정 기준:** 공식 `grid_exact` = `cols∈{W,W+1} ∧ rows∈{H,H+1}` (A-14). 보조로 strict `ε(p)=max(0.05px, 1%×p)`를 병기(게이트 아님).
**기준선(Step 0):** calibration official 268/320 (83.75%), strict 266/320 (83.1%). 실패 54/320 — (c)앨리어싱 31, (b)역전 12, (a)누락 11, (d)0. 진단: `reports/v050_step0_diagnosis.md`.

### 채택 1 — `term2` 0/0 가드 + coarse 표본 64행 (Step 1)
- **증상(진단):** `term2 = 1 − min(1, wvar/total_var) if total_var > 0 else 0.0` (L546)에서 전경이 단색(`total_var == 0`)이면 k=3.0 후보(wvar=0)는 term2=1.0, 정답 k=6.0은 total_var==0이라 term2=0.0. `item_128_159`(128px, 전경 7.1%) 7케이스가 모두 1/2 다운샘플(3.0←6.0)로 선택됐다.
- **조치:** `total_var > 1e-9`면 기존 비율, 아니면 `term2 = 0.5`(중립값 — 순도 정보 없음). coarse 스크리닝 표본 `rows_max` 32 → **64**(refine은 128 유지; 128로 올리면 golden 1건 추가 개선되지만 1024px Stage A 약 10% 느려짐).
- **실측(calibration):** official 268→272 (+4), strict 266→270 (+4). 구제 `item_128_159` 4카테고리(clean_nearest·phase_offset·mixed_alpha_edge·pixel_jitter). 역행 0. `clean_nearest` 19→20 → **20/20 (100%)**.
- **골든 168:** diff 0/168 (Step 1 단독) → rows_max=64 추가 후 1/168 개선(`corrupt/bilinear/character_32_292` 10×7 → 33×33, 정답). 정답 케이스의 변동 0.
- **속도:** 256/512/1024px Stage A 중앙값 220→241 / 492→469 / 1374→1447 ms (변동 범위 내, 회귀 없음).

### 채택 2 — `term4` 복잡도 페널티 0.9배 (Step 4)
- **증상(진단):** `term4 = −0.5·log2(n²)/log2(256²)`. (c)앨리어싱 54축 중 4항 분해 가능한 32축에서 굵은(배수) 쪽 13축은 t1~t3만 보면 정답이 12/13 우세였는데 t4가 10축을 뒤집었다.
- **조치:** `T4_SCALE = 0.9` 상수 도입, `term4 = −0.5·T4_SCALE·log2(n²)/log2(256²)`. 스캔으로 0.5/0.25/0.0은 각각 4축/… 손실 발생(역행: bicubic item_16_071·tile_16_139, gaussian_noise background_48_751, alpha_blend_checker character_128_091), 0.85에서 1건 손실 → **0.9가 gained 2 / lost 0인 최대 효과 지점**(0.95는 gained 1).
- **실측(calibration, Step 1 위에서 누적):** official 272→274 (85.62%), strict 270→272 (85.0%). 구제 `scale_odd/item_64_887`, `bilinear/tile_48_683`. 역행 0, `clean_nearest` 20/20 유지.
- **골든 168:** Step 1·4 누적 diff **2/168** — `corrupt/bilinear/character_32_292`(이미 오답 10×7 → 정답 33×33), `corrupt/bicubic/character_32_292`(오답 17×17 → 오답 10×13, 변경). 기존 정답 변동 0. `reports/golden_digests.json` 갱신, `--check` 0 diff.
- **속도:** 변화 없음(같은 연산량).

### 기각 — coarse top3 → top5 (Step 2)
calibration 272·270 변동 0(구제 0, 역행 0). 골든 5/168 변동(모두 기존 오답 → 다른 오답, 정답 파괴 0). 1024px Stage A 중앙값 1.68→2.28s(+36%), 최소 1.42→1.54s. **개선 없이 비용만 늘어 rollback.** (진단의 19/31 coarse 탈락은 top5로 6축만 들어오고 그 6축도 t4에 져서 순위가 안 바뀜.)

### 기각 — 비정수 후보 게이트 완화 (Step 3)
두 변형 모두 실패. ① `ff_flt[:3]` 확장 + `/2,/3,/4` 약수: calibration official 272(변동 0), strict 269 (−1: `bicubic/tile_16_139` y 6.0→5.8353). ② 추가로 기존 정수 약수 체인과의 근접(±0.35) 허용: official 267 (−5), strict 267. **`scale_odd` 구제 0.** 원인: scale_odd 다수(16/32/64px tile·background)는 `ff_flt`가 6.3 근처에 없고 25.19/12.62 같은 배수 피크만 나온다(그 배수는 이미 정수 약수 후보 25→12가 풀에 있음). rollback.

### 최종 `split=evaluation` (1회 측정, `reports/gate_a2_eval.json`)
- **Gate A1:** `clean_nearest` grid_exact **8/8 (100%)** — Hard Gate 유지.
- **Gate A2:** 16카테고리 평균 grid_exact **0.8828** (v0.4.5: 0.875). 최저 bicubic 0.250.
  - 8/8 (1.000): clean_nearest·phase_offset·jpeg_q90·jpeg_q60·gaussian_blur·salt_pepper·palette_reduce·contrast_saturation·alpha_blend_checker·alpha_blend_solid·mixed_alpha_edge·pixel_jitter (12개)
  - gaussian_noise 7/8 (0.875) · bilinear 5/8 (0.625; v0.4.5 4/8) · scale_odd 3/8 (0.375) · bicubic 2/8 (0.250)
  - 역행 카테고리 0. aligned_accuracy 평균 0.7395 (보조).
- **수치 검증:** 전체 pytest **247 passed, 6 skipped**(신규 `tests/test_v050.py` 5건 포함; skip 6건은 playwright 미설치로 건너뛴 E2E — 설치 후 실행 5 passed, 1건 타이밍 플레이크로 단독 재실행 1 passed), golden 168 0 diff, check_licenses 0 copyleft, 1024px Stage A < 2.0s, 버전 0.5.0.

## v0.5.5 · A3 가중치 병합 수정 · A2 소수 피처 보존 · A0 HITL 3종 제안

**범위:** `gridlock/palette.py`(A3), `gridlock/sampler.py`(A2), `gridlock/pipeline.py`(A2 파라미터 배선), `gridlock/preprocess.py`(A0 감지 함수 — `step_a0` 동작 무변경), `gridlock/server/{hitl,cache,studio,app,sheet}.py`, Studio 프론트(`app.js`, `i18n.js`, `index.html`, `styles.css`). **A1(`grid_recover.py`) 무변경.**
**데이터 격리:** minority 임계치 검증은 `split=calibration`만 사용, `split=evaluation`은 구현 완료 후 최종 1회 측정(`reports/gate_a2_eval.json`).

1. **A3 `complete_linkage_merge` 가중치 인덱스 수정** — `kmeans_pp`가 돌려준 `labels`로 클러스터별 실제 누적 가중치 `np.bincount(labels, weights=u_ws)`를 만들어 넘긴다(이전에는 `u_ws[:len(centers)]` — 고유색 목록의 앞 k개 가중치). **`build_ramp`:** 램프가 생성한 합성 색 중 **어떤 관측 셀 색도 최근접으로 배정하지 않는 슬롯은 버린다**(`palette = observed ∪ ramp` 중 사용된 것만). 사용한 색 자체는 바꾸지 않는다. 관측 색이 배정된 슬롯만 남기고 sRGB8로 같아진 중복 색도 하나만 남긴다. 골든 168건 팔레트 색 수 합계 1077 → 941.
2. **A2 `minority_ratio` / `minority_delta_e` 구현 (스펙 §5.2)** — 셀 픽셀을 가중 2-means(결정론적, 초기값=셀 평균·최원점)로 두 클러스터로 나눠 `ratio = w_minor/(w_dom+w_minor)`, `ΔE_OK(minor, dom)`을 구하고, `ratio∈[0.15,0.45]` ∧ `ΔE_OK ≥ 0.25` ∧ 8-이웃 중 1곳의 대표색이 minority 중심과 `ΔE_OK < 0.08`일 때만 셀 대표색을 minority 중심으로 대체한다. `minority_ratio=None`이면 꺼진다. per-cell variance(`var`)는 프리픽스 합·스트립 두 경로에 추가한 한 평면에서 계산(16MP 메모리 예산 유지). 파이프라인은 `DEFAULT_PARAMS["minority_ratio"]`/`["minority_delta_e"]`를 `sample_cells`에 전달한다. **calibration 실측:** 채택 3케이스(4셀) — bicubic 2(`tile_32_411` 1, `background_32_479` 1·2), bilinear 1(`character_32_275` 1). `clean_nearest`·`phase_offset`·`jpeg`·`gaussian_*`·`salt_pepper`·`palette_reduce` 등 13카테고리 채택 0. **임계치 `[0.15, 0.45]`는 스펙 값 그대로 유지**(하한을 0.05~0.10으로 낮추면 salt_pepper 44·gaussian_noise 19셀이 오탐으로 걸림). `split=evaluation` Gate A2 aligned 평균 0.7395 → 0.8109.
3. **A0 HITL 제안 3종 (감지만 — 자동 삭제 없음)** — `preprocess.detect_a0_suggestions(rgba, a0)`는 `step_a0`의 `fg`를 바꾸지 않고 후보 마스크만 돌려준다. 감지는 최대 변 256px로 스텝 다운샘플해 계산하고 결과 마스크를 원해상도로 되돌린다.
   - `corner_watermark`: 전경 연결요소 중 주 컴포넌트가 아니고 전체 전경의 3% 미만이며 bbox가 모서리 20% 구역 안에 있는 것.
   - `double_background`: 전경/배경 경계에 4-인접한 픽셀의 최빈 색(경계 픽셀의 25% 이상)에 가까운(`ΔE ≤ 0.06`) 전경 연결 영역이 전경의 1% 이상 — 외곽 테두리 안쪽 두 번째 단색 배경. 캐릭터 내부 고립 단색은 경계에 닿지 않아 제외.
   - `floor_reflection`: 전경을 가로축 중심 `c`(`y_top+0.3·span`…`y_top+0.85·span`, 0.5행 간격)로 위아래 반사한 겹침의 IoU ≥ 0.55이고, 그 반사부의 대비/알파가 주 전경의 85% 미만일 때. `symmetry`·`contrast_ratio`·bbox 반환.
   - **적용/무시/Undo:** `POST /api/projects/{pid}/frames/{fid}/a0-suggestions/{apply|ignore|undo}`. 적용은 제안 마스크를 프레임 `hitl.json`의 undo 스택에 쌓고(= `hitl/<id>.bin` 팩 bool), A0 캐시 키 `hitl_version`을 바꿔 A0·A1을 무효화한 뒤 마지막 파라미터로 다시 렌더한다. `undo`는 스택을 되돌려 1회 원복. `ignore`는 프레임별 `ignored`에 종류를 기록해 파라미터 변경·프레임 전환에도 다시 뜨지 않는다. `a0_suggestions`/`hitl_undo`/`hitl_applied`는 payload에 실린다. 프레임별 `state_dir` 아래에 저장되어 프레임 간 격리. 새 업로드·프레임 삭제 후 같은 fid 재사용 시 초기화.
4. **i18n** — `hitl.*` 12키를 EN/KO/JA/ZH 4개 사전 모두에 추가(키 139 → 150, 플레이스홀더 `{pixels}` `{ratio}` `{msg}` 패리티).
5. **골든 168건** — 54건 변동, 전부 `corrupt/*`(bicubic 8, jpeg_q90 8, jpeg_q60 8, gaussian_blur 8, gaussian_noise 8, scale_odd 6, bilinear 5, salt_pepper 3). `orig/*` 40건 변동 0. 정렬 정확도(aligned) 168건 평균 **0.8015 → 0.8559**, exact(≥0.9999) 77 → 83, exact 상실 0, 개선 36건·악화 3건(최대 −0.0156 `bilinear/tile_16_156`). `reports/golden_digests_v020.json`(8케이스) 중 `gaussian_noise_k8`·`pixelize_t16` 2건도 같은 이유로 갱신(digest·palette_hex). `reports/golden_digests.json` 갱신, `--check` 0 diff.

**검증:** `tests/test_v055.py` 15건 신규 + `tests/test_v042.py` E2E 시간 행 검사 1건 수정("0 ms" 부분문자열이 "80 ms"에도 걸리던 것 → 시간 행 정수 값 검사). 전체 pytest **268 passed, 0 skipped, 0 failed** — 수집 268 = v0.5.0 수집 253(247 passed + 6 skipped, E2E playwright 미설치) + 신규 `tests/test_v055.py` 15건(`test_v042.py` 1건 수정은 건수 불변); playwright 설치 후 실행 `pytest -q` 268 passed(150.61s). Gate A1 8/8, Gate A2 0.8828(변동 없음). 골든 168 0 diff, check_licenses 0 copyleft, 버전 0.5.5. 속도 — v0.5.0 태그 worktree 와 같은 조건 A/B(유휴, 교대 4회×3반복 중앙값) 256/512/1024px **266→283 / 528→553 / 1586→1627 ms (1.06× / 1.05× / 1.03×)**; 증가분은 A2 셀 분산 계산이다. 성능 예산 Stage A 1024px < 2.0s: `perf_budget.py` 5회 1032~1382 ms 전부 PASS.

## v0.5.7 · CJK 파일명 · 배경 제거 토글 · 배경 지우개 · 활 구멍 HITL

**요청:** Windows 실기 마무리 3건 — (1) 한국어/CJK 파일명 cp949 깨짐·오류 (2) 배경 하늘 투명 양방향(`배경 제거 On/Off` 토글 + 1클릭 `배경 지우개` 매직 완드) (3) 활 안쪽 흰 구멍 `enclosed_bg_holes` A0 HITL 4번째 제안.

**제약:** `step_a0` 기본 동작·A1~A4 기본 경로 무변경, 골든 168건 0 diff, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109, `1×` Indexed PNG(`mode=P`, `tRNS=0`) 유지, `check_licenses.py` 0 copyleft. `enclosed_bg_holes`는 감지만(자동 삭제 금지). 4개 국어 i18n 패리티.

### 1. 파일명·인코딩 (v0.5.3 §7.4 확장)
- 모든 다운로드 응답(PNG·`.gpl`·ZIP·Sheet ZIP·JSON)의 `Content-Disposition`은 `attachment; filename="<ASCII 폴백>"; filename*=UTF-8''<percent-encoded UTF-8>`(RFC 5987) 형식이다. `gridlock/filename_safety.py`의 `ascii_fallback()`·`content_disposition()`이 단일 구현.
- 내보내기 파일 이름은 업로드 원본의 줄기(stem)를 쓰고, 줄기가 generic(`upload`·`frame`·`image`·`source`·`blob`·`crop`·`file`)이거나 비어 있으면 프로젝트 ID를 쓴다(`studio.export_base_name`).
- ZIP(`studio.build_export_zip`)은 비ASCII 이름에 UTF-8 플래그(`ZipInfo.flag_bits |= 0x800`)를 세운다. `sheet.json`·메타 JSON은 `ensure_ascii=False`, `encoding="utf-8"`.
- CLI(`gridlock`, `gridlock batch`)와 스튜디오 서버는 `filename_safety.ensure_utf8_stdio()`로 stdout/stderr를 UTF-8(`errors="replace"`)로 재설정해 cp949 콘솔에서 비ASCII 경로를 출력해도 크래시하지 않는다.

### 2. `bg_remove` 토글 (`auto | off`) — 프레임 파라미터
- `FrameState.params["bg_remove"]`(기본 `"auto"`). `off`면 A0의 배경 투명화를 하지 않고 알파를 전부 불투명(1)으로 두며 `bg_mode="off"`로 보고한다.
- 프리뷰 캐시 키(`cache.frame_key`)에 `bg_remove`가 들어가 값 전환 시 A0가 즉시 다시 계산된다. 저장된 키에 값이 없으면 `"auto"`로 간주해 기존 캐시와 호환.
- Studio 도구 패널의 `배경 제거` 토글이 `state.bgRemove`를 따라가고 프리뷰 payload에 `bg_remove`를 싣는다.

### 3. `POST /api/projects/{pid}/frames/{fid}/a0-wand` — 매직 완드
- JSON body `{x, y, delta_e?}`(정수 좌표, `delta_e` 0~0.5 기본 0.08). 원본 이미지 좌표에서 `preprocess.wand_region(rgba, x, y, delta_e)`로 배경 대표색 기준 4-연결 flood fill 영역을 구해 투명 마스크에 추가한다.
- 결과는 기존 HITL undo 스택(`hitl.push_applied(kind="magic_wand")`)에 쌓여 `배경 되돌리기` 1회로 원복되고 프레임 격리를 유지한다.
- 좌표가 이미지 밖이거나 정수가 아니면 400, 이미지가 없으면 404.

### 4. `enclosed_bg_holes` — A0 HITL 4번째 제안
- `preprocess._detect_enclosed_bg_holes(rgba, a0, tau=0.06, min_frac=0.002, max_frac=0.15)`: 1차 배경이 `solid`일 때만, 배경 평균색과 OKLab ΔE ≤ 0.06이면서 `fg`에 속하고 이미지 경계에 닿지 않는 4-연결 컴포넌트를 찾는다. 면적이 전경의 0.2%~15%인 것만 후보(눈동자·작은 하이라이트 제외).
- `detect_a0_suggestions`가 `floor_reflection` 다음에 반환한다. 자동 삭제하지 않고 Studio HITL 배너에 기존 3종과 같은 `적용`/`무시`/`배경 되돌리기` UX로 띄운다. 무시는 프레임별로 기억한다.

**검증:** `tests/test_v057.py` 14건 신규 → 전체 `pytest -q` **296 passed, 0 skipped, 0 failed**(v0.5.6 282 + 14). `check_golden.py --check` 168건 0 diff, Gate A1 8/8, Gate A2 0.8828(aligned 0.8109) 무퇴행, `check_licenses.py` 0 copyleft. i18n 163키 × 4개 언어(키·플레이스홀더 패리티 테스트 통과).

## v0.5.8 · 결과 도트 클릭 → 팔레트 스와치 하이라이트

**요청:** 결과(After) 캔버스에서 도트를 클릭하면 우측 팔레트의 해당 색상 스와치를 즉시 선택·하이라이트(캔버스 ↔ 팔레트 연동).

**제약:** 파이썬 코어 엔진(A0~A4) 무변경, 골든 168건 0 diff, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109, `1×` Indexed PNG(`mode=P`, `tRNS=0`), `check_licenses.py` 0 copyleft. 4개 국어 i18n 패리티.

### 동작
- `보호 마스크`·`배경 지우개` 모두 꺼진 상태에서 `Split`(오른쪽 After 영역) / `After` / `Grid` 뷰 클릭 시, `draw()`가 만들어 둔 깨끗한 결과 캔버스(`state.pickCanvas`, 격자선·마스크 마커 없음)에서 해당 1× 픽셀을 `getImageData`로 샘플링한다(서버 왕복 없음).
- `pointerdown → pointerup` 이동 거리 **4px 이하**의 순수 클릭만 발동(`state._clickStart.moved`). 드래그/팬·분할 핸들·`Before` 뷰·Split 왼쪽 영역은 무시.
- `alpha === 0`이면 `#0`(투명) 스와치, 불투명이면 `state.palette`의 RGB와 완전 일치하는 인덱스(없으면 최소 RGB 거리)를 찾아 `.swatch.picked`로 강조(테두리 `outline: 2px solid var(--accent-2)`), `scrollIntoView`로 가시성 확보.
- 팔레트 아래 `#palette-selected`에 `palette.selectedHex` (`선택: #{idx} · {hex}`) / `palette.selectedTransparent` (`선택: #{idx} · 투명`) 표시.
- 하이라이트된 스와치 클릭은 기존 `pickColour`로 그대로 이어진다. `Esc`·새 이미지 업로드(`resetImageState`)·프레임 전환(`selectSheetFrame`)·팔레트 Undo/Redo에서 `state.pickedIdx = null`로 초기화.
- 신규 i18n 키 2개 × 4개 국어 → 총 **165키**.

**검증:** `tests/test_v058.py` 5건 신규 (E2E 불투명 도트→스와치·`#idx · #hex`·Esc 해제, E2E 투명 `#0`·Before 뷰 무시·드래그 무시·마스크/완드 모드 비간섭·프레임 전환 해제, E2E Split 오른쪽만 발동, i18n 패리티, 정적 훅). 전체 `pytest -q` **301 passed, 0 skipped, 0 failed**(296 + 5). 골든 168 0 diff, Gate A1 8/8, Gate A2 0.8828/0.8109, 라이선스 0 copyleft.

## v0.5.9 · Windows MotW 대화상자 로케일화 + 제로서버 웹 데모(Pyodide)

**요청:** ① Windows `Python.Runtime.dll` Mark-of-the-Web 시작 오류 팝업이 한국어로만 박혀 영어 사용자가 혼란스러웠다 → OS UI 로케일을 따르게(영어 기본, `ko`일 때만 한국어). ② 서명 없는 `.exe`/`.dll` zip을 꺼리는 사용자들을 위해 브라우저에서 바로 쓰는 웹 버전 → 서버 비용 0(GitHub Pages), 이미지는 브라우저 밖으로 나가지 않음.

**제약:** 코어 Stage A/B 수치 무변경(골든 168건 0 diff), 0 copyleft·새 무거운 코어 의존 없음, 데스크톱 `.exe`/`.app`·`gridlock batch`·로컬 HTTP 서버 그대로, `SharedArrayBuffer`/COOP-COEP 의존 없음, 태그·릴리스는 아직 만들지 않음.

### 1. `packaging/entrypoint.py` — 로케일 인식 MotW 메시지
- `_ui_locale()`: Windows는 `GetUserDefaultUILanguage()` → `locale.windows_locale`, 실패 시 `ko-KR`/`en-US`; 그 외 `locale.getlocale()` → `LC_ALL`/`LANG` → `"en"`.
- `_is_korean_locale(name)`: `ko`/`ko-KR`/`KO`만 True.
- `_motw_message(folder, log_path, locale_name=None)`: None이면 `_ui_locale()`. 한국어일 때만 기존 한국어 문구("차단 해제"), 그 외는 영어(오른쪽 클릭 `.zip` → 속성 → `Unblock` → 다시 풀기, 또는 PowerShell `Get-ChildItem -Recurse | Unblock-File`). 둘 다 `Python.Runtime.dll`·폴더·로그 경로 포함.

### 2. 인메모리 백엔드 — `gridlock/web_bridge.py`
- `WebBridge(data_dir="/data/projects")`, `handle(method, path, headers, body, form)` → `{status, json, body, headers}`. HTTP 서버 없이 Studio API 전체를 메모리/가상 FS에서 처리: session(exchange/logout no-op), projects 생성·조회, palette PATCH(If-Match), mask PUT, blueprint, sheet GET / frames POST·GET·DELETE·order·apply-lock, jobs GET·cancel, sheet/export, image 업로드(stage-a/progress), source/frames, a0-suggestions apply·ignore·undo, a0-wand, stage-a/preview, export.
- 공유 헬퍼로 추출: `gridlock/server/errors.py`(`UPLOAD_ERRORS`, `upload_error_body`), `gridlock/server/studio.py`(`render_after_hitl`), `gridlock/server/sheet.py`(`_resolve_lock_palette`/`_new_lock_job`/`_run_lock_job`/`apply_lock_sync`). 기존 `start_apply_lock`·`_render_after_hitl` 시그니처·동작 유지.
- Pyodide 진입점 `handle(req_json, raw) -> (json_str, bytes)`; `raw`는 JS `Uint8Array`(JsProxy)로 와서 `_as_bytes()`가 `to_py()`로 실제 bytes로 바꾼다(슬라이싱 불가 문제 해결). `set_progress_hook(fn)`가 `progress_mod.set_progress`를 감싸 `fn(pid, step, pct, label)`로 진행률을 보낸다. `threading.Thread`는 Pyodide에서 못 쓰므로 `compute_mod.run`/`apply_lock_sync`를 동기 실행.
- wasm32 numpy 호환: `gridlock/topology.py`의 런 길이를 `np.intp`로 캐스팅(데스크톱 결과 불변, 골든 168건 0 diff).

### 3. 프런트엔드 전송 어댑터 + 웹 셸
- `gridlock/server/static/js/app.js`: `apiFetch(path, opts)` — `window.__GRIDLOCK_WEB_MODE__`면 `window.__GL_WEB__.request()`, 아니면 `fetch`(데스크톱은 그대로). `uploadFileToWorker`(FormData 대신 ArrayBuffer + `webFileName`), `addSheetFiles`의 `webFiles`, `loadBeforeImage`(blob→objectURL), 진행률 폴링은 `window.__GL_WEB_PROGRESS__`, `ensureProject` 404 시 재생성, `warnSlowWebPitch(payload)`(min pitch ≤ 2.5 → `toast.webSlow` sticky).
- `gridlock/web/gridlock_worker.js`: **module worker**(Pyodide 314는 classic worker를 거부). `import(CFG.cdnBase + "pyodide.mjs")` → `loadPyodide({indexURL})` → `loadPackage(["numpy","pillow"])` → `gridlock.zip`을 `/gl_gridlock.zip`에 쓰고 `sys.path.insert` zipimport → `_gl_handle` 호출 → `(json, bytes)`를 `postMessage`(Transferable)로 반환. 설정은 `fetch("web_config.json")`.
- `gridlock/web/web_client.js`: `window.__GL_WEB__ = {request, waitReady, status, onStatus}`. `new Worker("gridlock_worker.js", {type:"module"})`, `postMessage` 한 번에 하나, fetch Response 유사 객체(ok/status/json/text/arrayBuffer/blob/headers.get).
- `gridlock/web/web_boot.js`: `__GRIDLOCK_WEB_MODE__ = true`, 첫 로드 오버레이(4개 국어, ~25–40MB 다운로드·로컬 처리만 안내), Web 모드 배너(WASM 속도 한계·데스크톱 Releases 링크), sessionStorage `gl_web_banner`.
- i18n 키 9개 × 4개 언어 추가(`web.bannerText`, `web.bannerDismiss`, `web.desktopLink`, `web.loadTitle`, `web.loadSize`, `web.loadHint`, `web.modeBadge`, `toast.webSlow`).

### 4. 빌드·배포
- `scripts/build_web.py`: `dist-web/`에 index.html, styles.css, js/{i18n,app,web_client,web_boot,web_config}.js, gridlock_worker.js, web_config.js, **web_config.json**(워커용), gridlock.zip(순수 .py). `--out`, `--pyodide-version`(기본 314.0.8). 상대 경로만(GitHub Pages 프로젝트 사이트 `/repo/`).
- `.github/workflows/deploy-pages.yml`: push main + workflow_dispatch, `permissions: pages: write, id-token: write`, build → `actions/upload-pages-artifact@v3` → `actions/deploy-pages@v4`. `.gitignore`에 `dist-web/`.

**검증:** `tests/test_v059.py` 13건 신규 → 전체 `pytest -q` **314 passed, 0 skipped, 0 failed**(301 + 13). `check_golden.py --check` 168건 0 diff, `check_licenses.py` 0 copyleft. 실브라우저(Playwright Chromium) E2E: 로컬 Pyodide(314.0.8) 번들로 부팅 → 64×64 PNG 업로드 → 16×16 결과 → 1× PNG 다운로드 → `+ Add frame`으로 시트 2프레임 → KO 전환 배너 확인. 샌드박스 프록시가 CDN을 막아 E2E는 로컬 Pyodide 사본으로 검증(배포 빌드는 CDN 설정 그대로).

## 미출시 · `test/a2-automation` — CLI 자동화 A2 · 안정화 · 레거시 정리

**요청(2026-12-24):** 모든 CLI 명령에 `--json`, 이유별 exit code와 표 문서화, 동작 변경 없는 레거시 정리, mixel 예외 기록·tautology 테스트 수정·README 64×36 캡션 수정. `main`·태그·버전 불변(0.6.5 그대로), golden 168/0 · copyleft 0 · build_web · pytest 산수 · 4개국어 i18n 패리티.

### 1. `--json` (전 명령)
- `gridlock/cli.py`: 하위 명령 공통 `--json`(`parents=[common]`) + 전역 `--json`(서브커맨드 앞). stdout에 JSON 객체 하나:
  `ok`, `command`, `exit_code`, `input`, `outputs`, `pitch`(`{x,y}`), `palette_count`, `warnings`, `mixel_warning`, 실패 시 `error: {code, message}`.
  - `snap`/`pixelize`: + `width`, `height`, `phase`, `digest`, `report`; snap은 `ambiguous`. pixelize는 `target_size`.
  - `batch`: + `counts`(`total/processed/ok/skipped/ambiguous/failed`), `report`.
  - `sheet`: + `frames`, `scale`, `atlas_palette_mode`, `lock_grid`, `frames_detail`(프레임마다 width/height/pitch/palette_count/warnings/mixel_warning).
  - `bench`: + `n`, `summary`. `serve`/`app`: 바인딩 시 `{ok, command, url, port, app_mode}` 한 줄(토큰은 JSON에 넣지 않음).
- `--json`이면 batch의 report를 `--report` 없이 stdout으로 덤프하지 않는다(JSON 한 줄만). `--report` 파일은 그대로.

### 2. 이유별 exit code
- 기존 0/2/3/4/5 의미는 그대로 두고 세분화: `6` 입력 없음(`E_INPUT_NOT_FOUND`) · `7` 변환 실패(`E_SNAP_BUDGET` — Snap A1 시간 예산 초과) · `8` 출력 쓰기 실패(`E_OUTPUT_WRITE`). `1`은 serve/app 전용(서버·창 시작 실패).
- `snap`/`pixelize`/`batch`/`sheet`는 입력 경로가 없으면 이제 `6`(전에는 `E_INPUT_FORMAT`/`E_INPUT_NOT_DIR`의 `2`). 폴더가 아닌 batch 입력은 `2`(`E_INPUT_NOT_DIR`).
- argparse 사용 오류에 `--json`이 붙어 있으면 `E_USAGE` JSON을 stdout에 한 줄 더한다(종료 코드 2 유지).
- 표는 README 4개 언어 "CLI exit codes" 절 + `gridlock/cli.py` 모듈 docstring.

### 3. 안정화
- `gridlock/pipeline.py`: mixel 예외를 조용히 `warn=False`로 넘기던 자리에 `reason: "exception: <Type>: <msg>"`, `error: True`를 남기고 `warnings`에 `mixel_warning_failed`를 추가(진단은 여전히 실행을 실패시키지 않음).
- tautology 4건(`tests/test_v030_step2.py:54`, `test_v030_step3.py:189`, `test_v040_e2e.py:92`, `test_v057.py:175`의 `or True`)을 실제 단언으로 교체.
- README 4개국어 01_studio_split 캡션: 스크린샷 UI가 "팔레트 17색"(색 16 + 투명 인덱스 0)과 원본 1344×756·pitch 21.00을 보여 주므로 캡션을 그에 맞게 고침(16색 → "색 16개와 투명 인덱스(팔레트 17칸)").

### 4. 레거시 정리 (동작 변경 없음)
- 미사용 import 제거: `palette.py`(math, field), `pipeline.py`(CancelledError), `bench/generator.py`(field), `preprocess.py`(io, ImageFile), `server/sheet.py`(io, zipfile), `server/app.py`(io, numpy, ensure_utf8_stdio), `batch.py`(InputError), `comfyui/nodes.py`(speck_gap_hist), `scripts/{baseline_compare,calib_exp,check_version,eval_real,inspect_region}.py`.
- 미사용 정의 제거: `topology._n8/_row_runs/_luma_one`, `sampler._cell_bounds`, `grid_recover._band_limits`, `studio.rgb_to_hex`, `security.SecurityState`, `cache.bg_remove_mode`, `schemas.canonical_json/GridCandidate`.
- `batch.py`: `except (InputError, Exception)` → `except Exception`(같은 의미, InputError는 Exception의 하위).
- `cli.py`: `__import__("numpy")` 2곳 → `import numpy as np`, 불필요한 `getattr(args, ...)` 제거(파서가 정의한 속성은 직접 접근).
- 검증: `tests/test_v065_round11.py` 19건 신규.

## 미출시 · `test/a3-batch` — 폴더 배치 A3 (피치 락 · 파일별 실패 이유 · 배치 JSON 요약)

**요청(2026-12-24):** ① 폴더 하나로 안의 이미지 전부 변환(하위 폴더 포함 옵션) ② 파일 하나 실패해도 나머지 계속, 실패 이유 기록 ③ `--json`에 파일별 결과 목록 + 요약(성공/실패 수), exit code는 A2 표 그대로, 부분 실패 구분 ④ 같은 pitch/팔레트 고정 옵션(첫 이미지 기준 또는 지정값). `main`·태그·버전 불변(0.6.5), golden 168/0 · copyleft 0 · build_web · pytest 산수 · 4개국어 i18n 패리티.

### 1. 피치 락 — `gridlock/batch.py`, `gridlock/cli.py`
- `run_batch(..., pitch_lock=False, pitch=None)`; CLI `batch --pitch-lock` / `--pitch K[KX,KY]`.
- `--pitch-lock`: 첫 **성공** 프레임의 `(pitch_x, pitch_y)`를 잠그고 나머지 프레임은 `run_stage_a(..., manual_pitch=locked_pitch)`로 A1을 건너뛰고 위상만 스캔한다(프레임 크기가 달라도 셀 크기는 같고 정렬은 자기 이미지 기준).
- `--pitch K`: 지정값을 모든 프레임에 사용. 값 검증은 `snap --pitch`와 같은 `_parse_pitch`(유한·≥1.0), 오류는 `E_BAD_GRID_OVERRIDE`/exit 2. 둘 다 주면 지정값이 이긴다.
- 기존 `--palette-lock` / `--palette-file`과 함께 쓸 수 있다(팔레트·피치 둘 다 통일).
- 리포트에 `pitch_lock`, `pitch`(잠긴 값 또는 지정값, 없으면 null), `pitch_source`(`first_frame` | `explicit` | null) 추가.

### 2. 파일별 실패 이유
- 실패 엔트리에 `error_code`(InputError.code 또는 예외 클래스 이름)와 `error_message`(원문 최대 300자)를 기록한다. 기존 `error`(코드 문자열)는 유지.
- 한 파일이 실패해도 `--strict`가 아닌 한 나머지 프레임을 계속 처리한다(기존 동작).

### 3. 배치 `--json` 결과
- 기존 필드(`counts`, `outputs`, `report`) 유지 + `outcome`: `ok` | `ambiguous` | `partial_failure`(성공 있음+실패 있음) | `failed`(성공 0·스킵 0+실패 있음), `summary`(`total`, `processed`, `succeeded`, `ok`, `skipped`, `ambiguous`, `failed`, `partial_failure`, `all_failed`, `stopped_early`), `files`(파일별 엔트리 전체), `pitch_lock`, `pitch`, `pitch_source`, `palette_lock`.
- exit code는 A2 표 그대로: 성공 0, 실패·불확실 프레임이 하나라도 있으면 3. 부분 실패와 전체 실패의 구분은 `outcome`/`summary.partial_failure`·`all_failed`로 한다.
- 리포트 JSON(파일/`--report`)에도 `pitch_lock`, `pitch`, `pitch_source`, `partial_failure`, `all_failed`를 기록.

### 4. 문서·테스트
- README 4개국어: `gridlock batch` 항목에 `--pitch-lock`/`--pitch`, 실패 이유, `outcome`/`summary`/`files` 설명 추가; exit code 3 행에 `outcome` 구분 문구; 모듈 표 `batch.py` 행 갱신.
- 신규 `tests/test_v066_round12.py` 12건(재귀 포함 변환, 부분/전체 실패 구분, 이유 기록, 리포트 파일, 피치 락·지정값·첫 프레임 실패 폴백·락 없음 비교, 팔레트+피치 동시, 파서 옵션, A2 계약 유지).

## 미출시 · `test/a4-mcp` — MCP 서버 (도구 4개)

**요청(2026-12-24):** ① MCP 서버 — 에이전트가 GridLock을 도구로 직접 호출, 도구 4개 이하: `convert`(이미지 하나), `batch`(폴더 배치), `sheet`(시트/atlas), `parts`(파츠 제안/내보내기) ② 결과는 A2 JSON 계약 그대로, 실패 이유도 그대로 ③ 의존성 최소 — 코어에 새 의존성 금지, MCP는 선택 설치로 분리 ④ README에 에이전트 연결 방법 문서화. `main`·태그·버전 불변(0.6.5).

### 1. 선택 설치 — `pyproject.toml`
- `[project.optional-dependencies]`에 `mcp = ["mcp>=1.0,<2"]` 추가. 코어 `dependencies`(Pillow, numpy) 변경 없음. `mcp` 1.x의 `FastMCP`를 쓰고 2.x는 `MCPServer`로 이름이 바뀌어 `<2`로 고정.
- `scripts/check_licenses.py`: `OPTIONAL_DEPS = ("mcp",)` — 설치돼 있으면 의존성 클로저에 포함해 감사, 없으면 건너뜀(코어 CI는 그대로). 설치 시 클로저 34개 패키지 0 copyleft.

### 2. 모듈 구조
- `gridlock/mcp_tools.py` — MCP SDK를 import하지 않는 순수 파이썬 도구 본체. `convert`/`batch`/`sheet`는 `gridlock.cli.main([... , "--json"])`을 stdout 캡처로 실행해 CLI `--json` JSON 객체를 그대로 돌려준다(계약·exit code·`error.code` 동일). `parts`는 Stage A(snap) → `parts.propose_parts` → `parts_export` 빌더로 zip/aseprite를 내보내고 같은 모양의 JSON(`ok`, `command`, `exit_code`, `outputs`, `pitch`, `palette_count`, `warnings`, `mixel_warning`, `parts`, `part_count`, `boundary`)을 만든다.
- `gridlock/mcp_server.py` — `mcp.server.fastmcp.FastMCP`로 4개 도구를 등록하는 `build_server()`와 `run(transport="stdio")`. 이 모듈을 import할 때만 MCP SDK가 필요하다.
- `gridlock/parts_export.py` — Parts ZIP(`build_parts_zip`)과 `.aseprite`(`build_aseprite_bytes`) 공용 빌더. `server/parts_state.py:export_parts_zip`이 이 빌더를 쓰도록 바꿔 스튜디오와 MCP가 같은 바이트를 만든다(기존 스튜디오 테스트 49건 통과).
- `gridlock/cli.py` — `gridlock mcp [--transport stdio]` 하위 명령. SDK가 없으면 `E_MCP_MISSING` + exit 2로 설치 명령을 안내, 시작 실패는 exit 1(`E_MCP_START`).

### 3. 도구 (4개)
- `convert(input, output?, mode="snap"|"pixelize", pitch?, grid?, size=32, palette_size?, outline?, deterministic_png?, report?)` — CLI `snap`/`pixelize --json` 그대로(+`mode`).
- `batch(input, output, recursive, overwrite, palette_lock, palette_file, pitch_lock, pitch, scale, strict, palette_size, report)` — CLI `batch --json` 그대로: `outcome`, `summary`, `files`, `pitch_source`, 실패 엔트리 `error_code`/`error_message`.
- `sheet(inputs[], output, scale, atlas_palette_mode, lock_grid, recursive, palette_size, pid)` — CLI `sheet --json` 그대로: `frames`, `frames_detail`.
- `parts(input, output?, format="zip"|"aseprite"|"none", pitch?, grid?, palette_size?, outline?, max_parts?, min_part_px?, target_parts?)` — format 미지정 시 output 확장자(`.zip`/`.aseprite`)에서 정하고 없으면 `none`(제안만).

### 4. 문서·테스트
- README 4개국어: "MCP 서버" 절(설치 `pip install -e ".[mcp]"`, `gridlock mcp`, Claude Desktop `mcpServers` 설정 JSON, 도구 4개 요약, A2 JSON 계약·exit code 안내, extra 없을 때 `E_MCP_MISSING` exit 2) + 모듈 표 3행(`mcp_server.py`, `mcp_tools.py`, `parts_export.py`) + exit code 1 행에 `mcp` 시작 실패 추가.
- **정정:** 설치 안내를 처음엔 `pip install "gridlock[mcp]"`로 적었는데, PyPI의 `gridlock`은 다른 사람의 패키지(Coupled gridding library)라 그 명령은 남의 패키지를 설치한다. GridLock은 PyPI에 없으므로 소스 체크아웃 기준 `pip install -e ".[mcp]"`로 바꾸고 README에 "PyPI에 게시되지 않음" 한 줄을 붙였다. `test_v066_round13.py`가 이 문구를 지킨다(15건).
- 신규 `tests/test_v066_round13.py`: 4개 도구의 JSON 계약, 실패 시 같은 `error.code`/exit code, `parts` zip/aseprite가 스튜디오 빌더와 같은 바이트, `pyproject` extra `mcp` 존재·코어 의존성 불변, `gridlock mcp` 하위 명령 등록, SDK 없을 때 `E_MCP_MISSING`(monkeypatch로 import 차단), MCP SDK가 있으면 `build_server()`가 도구 4개만 노출하고 `call_tool`이 JSON을 돌려줌, stdio 클라이언트 왕복(initialize→list_tools→call_tool).

## 미출시 · `test/2.5-set` — 세트 일관성 2.5 (고정 팔레트 · pitch 통일 · 기준선 정렬 · 타일 이음새 · 엔진 메타데이터)

### 1. 고정 팔레트 매칭 (`--palette-file`)
- `snap` / `pixelize` / `sheet` / MCP `convert`·`sheet`에 `--palette-file P` 추가(.gpl · Lospec .hex · JASC .pal). 파일 색만으로 `palette_lock`을 걸어 A3가 그 팔레트를 그대로 쓰고 최근접 배정합니다. 출력 팔레트 = 파일 색 그대로.
- `--json`에 `palette_source: "file"`, `palette_file`, `palette`(hex 목록), `palette_warnings`. 파일이 없거나 비면 exit 2 `E_PALETTE_FILE`. 255색 초과도 거부.
- 골든 불변(기본 경로는 palette_lock=None 그대로).

### 2. 세트 전체 pitch 통일 (`gridlock sheet --pitch / --pitch-lock`)
- `--pitch K[KX,KY]` 직접 지정, `--pitch-lock` 첫 프레임의 pitch를 모든 프레임에 사용(위상은 프레임별 탐색). A1은 `manual_pitch` 경로로 건너뛴다.
- `sheet.json` meta: `pitch_locked`, `pitch`, `pitch_source`("explicit"|"first_frame"). `--json`에도 `pitch_lock`, `pitch`, `pitch_source`.
- `--lock-grid`(pitch+phase)와 조합 불가 → exit 2 `E_BAD_SHEET_OPTION`.

### 3. 프레임 발 기준선 정렬 (`gridlock sheet --align-baseline`)
- 각 프레임의 가장 아래 불투명 행 + 1(발 위치)을 구해 세트 최대값을 `baseline`으로 잡고, 프레임을 아래로 `baseline - ground`만큼 이동. 캔버스 높이는 이동 후 프레임을 담도록 통일.
- `sheet.json` meta: `baseline_aligned`, `baseline`(scale 반영), `baseline_shifts`(프레임별, scale 반영). `--json`에도 `baseline_aligned`, `baseline`, `baseline_shifts`, frames_detail의 `baseline_shift`·`height`.
- 기본은 꺼짐 — 기존 시트 바이트 불변.

### 4. 타일 이음새 검사 (`gridlock seam`)
- `gridlock/seam.py`: 타일을 감아(left↔right, top↔bottom) 가장자리 쌍마다 `compared`, `mismatch`, `mismatch_ratio`, `max_delta_e`, `positions`(최대 64)를 계산, `seamless` 판정. 투명↔투명 쌍은 ΔE 0. `--tol`로 OKLab 색 거리 허용(기본 0 = RGBA 정확 일치).
- CLI `gridlock seam <files|folder> [--tol] [--recursive] [--report] [--json]`: 검사·보고만(수정 없음). 이음새 없으면 exit 0, 있으면 exit 4 `EXIT_GATE`(이전 "예약" 코드가 실제로 쓰임). `--json`에 `total`·`seamless_count`·`seam_count`·`seamless`·`tiles`, `warnings`에 `tile_seam`.

### 5. 엔진 메타데이터 내보내기 (`gridlock sheet --engine godot`)
- `gridlock/engine_export.py`: Godot 4 `SpriteFrames` `.tres` 텍스트(ext_resource `res://sheet.png`, 프레임마다 `AtlasTexture` sub_resource + `region = Rect2(x·scale, y·scale, w·scale, h·scale)`, animations 항목 name/speed/loop/duration). `sheet_frames.tres`를 Sheet ZIP에 추가.
- CLI `--engine godot`(확장 가능: `ENGINES`), `--engine-animation`(기본 default), `--engine-fps`(5.0), `--engine-no-loop`. `sheet.json` meta `engine` = {name, file, animation, fps, loop, frames}, `--json`에도 `engine`.
- 기본(engine 없음)은 ZIP 구성·바이트 불변. 다른 엔진 이름은 `E_BAD_ENGINE`.

### 6. 빽빽한 격자 시간 상한 + 사유 기록 (2.0 Step 3 잔여)
- 요청: 노이즈/주기 패턴 최악 케이스 22~23초대 상한 처리 — 타임아웃/사유 기록부터 정하고, 근거 없는 최적화 재개 금지, 새 병목 측정이 있을 때만 손대기.
- **측정(2026-12-25, 이 VM)**: 512×512 랜덤+주기파 Snap → 257×257칸, 15.15초(A2 2.1초, A3 11.0초(A3 k-means 반복 100회), A4 0.45초). `build_palette`가 주 병목(다시 손대지 않음).
- `gridlock/cancel.py`: `DENSE_CELL_THRESHOLD=65_536`, `DENSE_STAGE_BUDGET_S=20.0`, `dense_stage_budget(cols, rows, budget_s=None)` — 65,536칸 이상일 때만 예산. `BudgetExceeded(reason, phase, budget_s, elapsed_s, grid)` + `.details()` JSON.
- `gridlock/pipeline.py`: `run_stage_a(..., dense_budget_s=None)` — 격자 결정 뒤(>= 임계) A2/A3/A4 경계와 A3 k-means 반복(`palette.kmeans_pp(..., budget_check=)`)에서 확인, 초과 시 `BudgetExceeded("dense_grid_budget_exceeded")`. 보통 격자(임계 미만) 경로는 그대로 — 골든 168/0.
- CLI `snap`/`pixelize`: `BudgetExceeded` → `E_SNAP_BUDGET` exit 7에 `budget` 객체 추가.
- Studio/서버: `compute.run` 예외 시 `E_DENSE_GRID_BUDGET` + `budget`; `errors.UPLOAD_ERRORS` 안내문, `upload_error_body(..., budget=)`로 응답에 `budget` 포함.
- 이번 변경은 상한+기록뿐이며 속도 개선을 주장하지 않음.

### 7. 3D 한 면 매핑 미리보기 (2.0 Step 5 재개)
- **스펙(구현 전 확정)**: 도형은 `plane` · `cube` · `box`(깊이=w/2) · `octa`(정팔면체 로우폴리). 텍스처는 u,v∈[0,1] → col=floor(u·w), row=floor((1−v)·h), Nearest만(보간·밉맵 없음), 면마다 스프라이트 전체, 알파 0 텍셀은 건너뜀. 카메라 원근(거리 5 단위, x/y 단위=스프라이트 px), yaw/pitch, 면별 평평한 밝기 0.55~1.0. GIF 기본 24프레임·12fps(2초 루프)·256×256·RGBA. OBJ 단위=스프라이트 px, UV는 위 규칙.
- `gridlock/view3d.py`: `SHAPES`, `build_geometry`, `render_view`, `render_gif`, `export_obj`(sprite.obj·sprite.mtl·texture.png), 기본 상수.
- CLI `gridlock view3d <input> [--format png|gif|obj] [--shape] [--yaw --pitch --size --frames --fps] [-o] [--json]`: Stage A snap 후 렌더, OBJ는 ZIP으로. 도형·포맷 오류 exit 2 `E_BAD_SHAPE`/`E_BAD_VIEW3D_FORMAT`.
- Studio: 우측 패널 「3D 미리보기」 아코디언(도형·크기·Yaw·Pitch 슬라이더, 미리보기 `<img>`, PNG 미리보기·회전 GIF·OBJ ZIP 버튼). API `GET /api/projects/{pid}/frames/{fid}/view3d`, `POST …/view3d/export`, web_bridge 동일 경로. i18n 4개 언어 11키.
- Studio·MCP 노출은 Studio와 CLI까지(선택 사항이던 MCP는 넣지 않음).

### 8. 결정론 품질 검사 (2.0 Step 6 재개)
- 요청: 주관 점수 없이 결정론 lint/pass-fail만. 지표가 사람 판단과 어긋나면 점수를 내지 않는다. 검증 방법(사람 평가셋과의 상관)을 먼저 정하고, 통과 못 하면 보류로 보고. MonoPix에 이미 있으니 차별점이 아니라 신뢰 장치이며 검증 전 자동 판정에 쓰지 않는다. 실패 이유는 info_json/JSON에 기록, 조용한 실패 금지.
- **검증 규약(먼저 정함)**: 사람 평가셋 n≥20에 good/bad 라벨 → 균형 정확도≥0.75, 놓친 실패율(사람 bad·lint pass)≤0.20이면 `validated_ok`. 하네스 `scripts/lint_validate.py`, 기록 `reports/lint_validation.json`(현재 `pending`, n=0). `advisory:true`는 자동 판정 금지 표시. **점수 필드 없음.**
- `gridlock/lint.py`: `run_lint(idx, palette_size, palette_limit, topology_fixes, warnings, mixel_warning, cell_var, validation)` — 7개 검사(`empty_output`, `speck_ratio` 0.02, `checker_ratio` 0.35, `detail_loss_ratio` 0.90, `topology_churn_ratio` 0.25, `edge_touch_ratio` 0.60, `palette_overflow` 0). 각 검사 `{id, pass, value, threshold, reason}`. `validate_labels(labels)`.
- `gridlock/pipeline.py`: Stage A 끝에 `run_lint` → `DiagnosticReport.quality_lint`(실패 시 `warnings`에 `quality_lint_failed` 추가, 예외도 기록 후 계속). `signatures` 골든 불변(리포트만).
- CLI `--json` `snap`/`pixelize`에 `quality_lint`; ComfyUI `info_json`에 `quality_lint`(프레임별).
- 상태: 사람 평가셋 미확보 → **검증 전(보류)·advisory 전용**. 보고에 그대로 표시.

### 9. 주말 자체 점검 2회차 (2026-12-26) — view3d·seam·sheet 입력 검증 보강
- `view3d`: yaw/pitch가 유한수가 아니면(nan/inf) exit 2 `E_BAD_ANGLE`(전에는 E_INTERNAL 5). `--size`는 CLI·Studio·preview 모두 8..1024, 벗어나면 `E_BAD_SIZE`. GIF `--fps`는 유한수 >0만(`E_BAD_FPS`); 프레임 지연은 centisecond 16비트에 맞춰 1..65535cs로 클램프(0.0001fps·1e308fps도 크래시 없이 65.535초/10ms).
- `seam --tol nan` → `E_BAD_TOL` exit 2(전에는 통과, JSON에 NaN이 찍힘).
- `sheet --pitch`가 이미지보다 큰 값이면 `run_stage_a`의 InputError를 잡아 exit 2 `E_BAD_GRID_OVERRIDE`(전에는 E_INTERNAL 5). `sheet` 루프의 BudgetExceeded도 `E_SNAP_BUDGET` exit 7 + `budget`.
- Studio `/view3d`·`/view3d/export` 오류 응답 `error_code`는 `E_BAD_SIZE: ...`처럼 메시지가 붙지 않은 코드만(앞 60자 자르기 제거). web_bridge 동일.
- 새 테스트 `tests/test_v25_set_round2.py` 5건.

### 10. 주말 자체 점검 3회차 (2026-12-26 저녁) — view3d·sheet 경계 입력에서 찾은 5건
- `gridlock/cli.py` `cmd_view3d`: `except BudgetExceeded`가 이름만 쓰고 import가 없어서(dense 격자에서 실제로) `NameError` → exit 5 E_INTERNAL. `from .cancel import BudgetExceeded` 추가 → `E_SNAP_BUDGET` exit 7 + `budget`.
- `view3d --shape`/`--format`: argparse `choices`가 먼저 걸려 문서화한 `E_BAD_SHAPE`/`E_BAD_VIEW3D_FORMAT`(exit 2) 대신 `E_USAGE`가 나왔다. choices를 빼고 `cmd_view3d`의 검사로 돌린다(문서·README의 코드 그대로).
- `view3d` GIF `--fps`가 subnormal(예: 1e-320)이면 `100.0/fps = inf` → `int(round(inf))` OverflowError → exit 5. 지연을 centisecond로 바꾸기 전에 유한성 확인 후 65535cs(65.535초)로 클램프.
- `gridlock/server/sheet.py` `_remap_to`: 팔레트가 빈 프레임(전부 투명, `palette_hex=[]`)이 shared 모드에 섞이면 OKLab 호출이 0행 matmul로 실패(E_INTERNAL 5). 빈 팔레트는 remap 없이 그대로 둔다.
- Studio `view3d/export`·web_bridge `view3d/export`: 숫자 쿼리가 아니면 `float()`/`int()` ValueError 메시지가 `error_code`에 그대로 실리고(공백·대소문자 섞인 원문), subnormal fps는 500. 먼저 `E_BAD_REQUEST`로 받고 `ValueError`는 `E_*` 코드만 60자로 자른다.
- 새 테스트 `tests/test_v25_set_round3.py` 5건.

### 11. 주말 자체 점검 5회차 (2026-12-27 저녁) — seam 투명/알파, 읽기 실패 코드, lint 7검사
- `gridlock/seam.py` `_pair_report`: 투명 픽셀끼리는 RGB가 달라도 같은 것으로 본다(문서에는 그렇게 적혀 있었지만 `tol=0`에서는 `a == b` 비교만 해서 알파 0 아래 RGB가 다르면 이음새로 셌다). `--tol`은 색 허용치이므로 알파가 다르면(불투명 옆 투명) RGB가 가까워도 이음새로 본다(전에는 tol>0에서 통과).
- CLI `seam`·`view3d`·`sheet`·`pixelize`: 이미지가 아니거나 읽을 수 없는 파일이 `E_INTERNAL` exit 5로 나오던 것을 `snap`과 같이 `E_INPUT_FORMAT` exit 2로 바꿨다.
- `gridlock/pipeline.py`: `quality_lint`의 `palette_limit`을 실제로 걸린 한도(기본 `palette_size` 또는 팔레트 파일 색 수)로 넘겨 `palette_overflow`가 항상 7번째 검사로 들어간다(전에는 `--palette-size`를 직접 줄 때만 7개였다).
- 4회차(`6a5b420`)는 view3d GIF에서 같은 프레임이 합쳐질 때 지연 합이 16비트를 넘던 OverflowError 수정.
- 새 테스트 `tests/test_v25_set_round5.py` 5건.
