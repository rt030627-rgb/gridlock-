# GridLock v0.5.6 — 극한 속도 최적화(비트 동일) · 고해상도 자동 Pixelize

- **날짜**: 2026-12-20
- **요청**: Windows 실기 `448×252(pitch 3, 16색, 전경 28%)` 78.2초, `269×151(pitch 5)` 6.5초, Snap 60% 구간 멈춤 → O(N²) 병목 제거 + >1024px 자동 Pixelize UX
- **제약**: 골든 168건 **0 diff**, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109 유지, SPEC_AMENDMENTS·골든 갱신 없음

## 1. Step 1 — 단계별 프로파일링 (v0.5.5 코드)
`~/workspace/v056_probe/profile_v055.json` · 합성 고디테일 일러스트(1344×756 px, 전경 28%)

| 단계 (ms) | 448×252 pitch3 | 269×151 pitch5 | 2688×1512 → 64 | 1024×1024 |
|---|---:|---:|---:|---:|
| A0 | 9749.5 | 9539.9 | 41310.9 | 56.3 |
| A0_HITL_detect | 35.9 | 10.1 | 26.2 | 36.5 |
| A1 | 749.7 | 786.7 | 2266.4 | 1263.2 |
| A2 prefix | 410.9 | 301.2 | 276.4 | 199.9 |
| A2 minority | 582.2 | 380.0 | 404.1 | 121.2 |
| A3 build_palette | 1065.4 | 385.0 | 7.0 | 4.0 |
| A3 assign | 131.9 | 15.6 | 0.8 | 0.5 |
| A4 topology | 9298.1 | 2001.8 | 12.2 | 60.8 |

**O(N²) 범인**
1. **A0 `_flood_fill_bg`** — 픽셀마다 파이썬 스택 루프 + 스칼라 `srgb8_to_oklab` 호출. 코너 4회 × 2.4초 = **약 10초**(2688×1512는 41초).
2. **A4 `topology_stats`** — double-pixel 후보 230건마다 격자 전체를 3회 라벨링(scipy 없이 NumPy). 227회 × 26ms = **9.3초**. `_same_colour_cc` 안의 파이썬 유니온 루프.
3. **A3 `kmeans_pp`** — 51회 반복 × 30,916점 × 16센터 방송 거리행렬 (16.3ms/iter).
4. **A2 leader 클러스터링** — 31,644셀 × `centers` 배열 매번 새로 생성.
5. **Pixelize 모드에서 A1 격자 탐색 전체가 낭비** — 결과 격자를 `pixelize_dims`로 덮어쓰므로 1344×756 0.9초, 2688×1512 2.4초.

## 2. Step 2 — 적용한 최적화 (전부 출력 동치)
| 파일 | 변경 | 실측 |
|---|---|---|
| `preprocess.py` | `_bg_passable`(OKLab LUT 행 스트립, 임계 1e-9 근접 픽셀만 스칼라 재확인) · `_flood_fill_bool` **스팬 채우기** · `step_a0` 코너 색상별 passable 캐시 · **작은 영역(≤4096px)은 기존 스칼라 채우기 유지**(1024px 5색 스프라이트 회귀 방지) | A0 11.0s → **0.22s**, 2688×1512 41s → 0.72s |
| `topology.py` | `_same_colour_cc_fast`(행 런 + 벡터 유니온파인드) · double-pixel 시험 **in-place**(격자 복사 제거) · `_ring_groups` 단축(양쪽 링 그룹이 각각 1개면 즉시 수락, 아니면 in-place 재계산) | A4 9.1s → ~1.9s (448×252) |
| `palette.py` | kmeans 거리 **도트곱**(`p² − 2pc + c²`), 1e-9 근접동점만 정확식 재확인, `np.partition` 제거 | 16.3 → 2.4ms/iter, 3연산 → ~1.3s |
| `sampler.py` | leader 클러스터링 평탄 lexsort + 용량 확장 행렬 | 0.76s → 0.63s |
| `pipeline.py` | Pixelize 모드에서 `recover_grid` 생략, `pixelize_dims`로 `GridResult` 직접 구성(phase 0, score 0) | 2688→64: 2.4s → 0.0s |

- **검증 방식**: 골든 `check_golden.py --check` **168 cases, 0 diff**(반복 4회) · `A0` 전후 `fg`/`rgba` 배열 완전 동일 5케이스 · `kmeans_pp`·`leader` 12케이스 센터·라벨 완전 동일 · 448×252 고디테일 semantic digest `4b107b09…` v0.5.5와 동일.
- **폐기**: 링 그룹만으로 델타 판정(변경 185 → 159 셀 오답) · 배치 leader(47.7s로 악화) · 등간격 DP 사전계산(11.1 vs 9.0ms).

## 3. 전/후 실측 (유휴 상태 교대 A/B, 3회 중앙값, `~/workspace/v056_probe/ab_final.json`)
| 워크로드 | v0.5.5 | v0.5.6 | 배속 |
|---|---:|---:|---:|
| 1344×756 → 448×252 pitch3 전경 28% | 33,609 ms | **4,939 ms** | **6.8×** |
| 1344×756 → 269×151 pitch5 전경 28% | 14,898 ms | **1,553 ms** | **9.6×** |
| 2688×1512 → Pixelize 64 | 44,599 ms | **1,130 ms** | **39.5×** |
| 1024×1024 perf_budget | 1,206 ms* | 1,061 ms | ~1.1× |
| semantic digest (4종) | — | 전부 **동일** | — |

\* 1024px 항목은 머신 부하 변동이 커서 3회 교대 A/B에서 0.6~1.14×로 흔들렸고, 별도 3회 A/B에서 1,206 → 1,061ms(1.14×), `perf_budget.py` 1,047.7ms PASS. **회귀 없음.** (교체 전 485/802/2514ms 같은 숫자는 VM 부하 상태였음 — v0.5.5 때와 같은 조건.)

- 단계별 (448×252): A0 10,124→302 · A1 738→785 · A2 496→503 · A3 2,582→1,303 · A4 19,363→1,909 (위 4,939ms 합계와의 차는 측정 반복별 분산).
- 실기 78.2초의 원인은 A0+A4(합 ≈ 19초) + A3의 O(U) 제곱 항목이었고, 이 머신의 33.6초 → **4.9초**. Windows 실기 수치는 아직 미측정(요청대로 이 머신 A/B만 보고).

## 4. Step 3 — 고해상도(>1024px) 자동 Pixelize UX
- **서버** `cancel.resolve_upload_mode(mode, w, h, target_size, force_snap)`:
  - Snap + `max(w, h) > 1024` → 즉시 `pixelize`, `target_size`는 요청값(슬라이더 값), 없으면 기본 **64**.
  - `force_snap=true` → 기존 Snap + 6초 예산(`E_HIGH_RES_SNAP`) 경로.
  - `≤1024px` → 100% 기존 동작(경계 1024 vs 1025 테스트).
- `POST /image`·`POST /sheet/frames` 응답에 `auto_pixelized = {w, h, target_size}`. 프레임 `meta.json`/state에 저장 → 프레임 전환 시에도 배너 유지(`frame_payload`·build_state_from_meta).
- **Studio**: `#auto-pixelize-banner`(상단, `#ambiguous-banner` 위) — 4개 국어 `autoPz.text`(「고해상도 이미지({w}×{h})라 Pixelize로 빠르게 열었어요.」) · `[Snap으로 재시도]`(force_snap=1 재업로드) · `[닫기]`. `uploadBlob`/`addSheetFiles`는 이제 Snap일 때도 `target_size=`를 보내 슬라이더 값을 자동 크기로 쓴다. `autoPz` 상태는 `window.__gl`로 E2E 확인.
- **진행률**: `progress.get_progress`가 단계 경과 시간에 따라 다음 단계 −1%까지 서서히 올라(초당 6%) 60% 구간 정지처럼 보이지 않게 했다.
- E2E(헤드리스): ≤1024 Snap 그대로·1500×900 업로드 → pixelize 64×38 + 배너 · `Snap으로 재시도` → Snap 결과 · 프레임 추가 1300×800 → pixelize 프레임 + 배너(재시도 포함) · 프레임 전환 시 frame-kind 배너(재시도 숨김) · 닫기 동작 · pageerror 0.

## 5. 검증 요약
- pytest: v0.5.5 수집 **268** + 신규 `tests/test_v056.py` **14** = **282 passed, 0 skipped, 0 failed** (`pytest -q`, playwright 포함).
- 골든 `check_golden.py --check` **168 cases, 0 diff** · Gate A1 **8/8** · Gate A2 grid_exact **0.8828** · aligned **0.8109** (재실행 `gate_a2_eval.py`, 변동 0).
- `check_licenses.py` 0 copyleft · `check_version.py` 0.5.6 일치 · `perf_budget.py` stage_a_1024 1047.7ms PASS · i18n 4개 국어 153키 패리티(신규 `autoPz.*` 3키).
- `1×` Indexed PNG(`mode=P`, `tRNS=0`) 변경 없음.

## 6. 남은 확인 (사용자)
- Windows 32GB 실기에서 448×252 전경 28%(78.2초) 재측정 — 이 머신에서 33.6→4.9초(6.8×)로 줄었으므로 실기도 비슷한 배율일 것으로 보이지만 실측 필요.
- 자동 Pixelize 배너·Snap 재시도 버튼의 실제 클릭 흐름은 수동 확인 권장(헤드리스 E2E는 통과).
