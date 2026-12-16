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
| Gate A2 손상 합성 | `>= 80%` | clean 100% / phase_offset 0% / bilinear 0% / jpeg_q90 5.5% / gaussian_noise 15.7% → **미달** | **FAIL (기록)** |
| A1 결정론 | GLSD1 일치 | 동일 입력 2회 다이제스트 동일 | PASS |
| CLI 종료 코드 | 0/2/3/4/5 | 정상 0, 잘못된 입력 2 | PASS |
| 16MP 메모리 | `< 150MB` | 1024px 경로에서 단일 소유 RGBA·타일 로컬 변환 구현, 피크는 별도 실측 안 함 | 미측정 |

**Gate A2 미달 원인(기록):** 위상 오프셋 입력에서 §2 규약 `n = ceil((W - x0)/k)`가 17셀을 내는데 정답지는 16×16이라 셀 수가 어긋나고, 부드러운 리샘플(bilinear)·JPEG·노이즈에서는 4항 점수가 굵은 피치를 선호합니다. 게이트 기준은 낮추지 않았고, 대응은 R12로 남겼습니다.

## M2 — 로컬 웹 콕핏 + 보안 (`0.4.0-beta`)

- 허용 목록 정적 셸(`index.html`, `styles.css`, `js/*.js`), `#token=` 1회용 교환(분당 10회 제한), `HttpOnly; SameSite=Strict` 쿠키, Host/Origin 검증(Bearer 면제), `If-Match`/`ETag \"<revision>\"`(상태 변경 6개 엔드포인트만; preview·GET 면제), 원자적 저장, 잡 영속화(`RUNNING → FAILED(interrupted_by_restart)`), `history/events.jsonl`, WS `/ws/jobs/{id}` Origin 검증.
- 보안 회귀 테스트 **16개 전부 통과**.
- 성능 예산(64×64 8프레임, p95): 팔레트 스왑 0.89ms `<20`, 위상 프리뷰 0.01ms `<50`, 재패킹 0.01ms `<200`, Stage A 1024px **1.32s** `<2.0` → **4/4 PASS**.

## M3 — Mode A-Sheet + Stage B + 익스포터 (`0.5.0`)

- `stage_b.py`: 시트 분할(`split_sheet`), 국소 위상 정렬(`align_sheet_phase`), 블루프린트 검증, **게이트 8종**(GATE_PALETTE·ALPHA_BINARY·HEIGHT_DRIFT·GROUND_ALIGN·CENTER_DRIFT·WIDTH_DRIFT·OUTLINE·FLICKER·LOOP_SEAM), 신장 보정 루프(최대 2회, `alpha>=13` un-premultiply), 패커(`padding >= 2*extrude`, `margin >= extrude`, 4096 초과 멀티시트), Aseprite JSON(pivot·frameTags·slice).
- 테스트 **14개 통과**.

## 테스트 총계

**81 passed** (0 failed) — `python3 -m pytest tests/ -q`

## 남은 일

1. **Gate A2**: phase_offset·bilinear·jpeg·noise 격자 복원 개선(R12). 후보 점수에 "이미지 크기의 정수 약수 피치 우선" 프라이어가 후보.
2. **16MP 피크 메모리** 실측(현재 1024px까지만 측정).
3. **Stage A → Stage B 실제 RGB 경로** 신장 보정 루프: 현재는 논리 인덱스의 최근접 스케일만 하는 근사(원본 RGBA 전처리 경로 통합 필요).
4. Gate A3(실입력 AI 이미지 20장+)는 데이터셋 미확보로 미측정.
5. `pixel-art-fixer` 비교 미수행(PyPI 부재).
