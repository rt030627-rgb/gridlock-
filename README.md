# GridLock

결정론적 픽셀 아트 정제(Pixelizer) + 일관성 스프라이트 시트 생성 시스템.
SSOT 스펙: `Gridlock_V08_Spec.md`(동결 기준선) + `Gridlock_V09_Spec.md`(정정 5건).
구현 중 발견한 스펙 보정은 `SPEC_AMENDMENTS.md`에만 기록.

## 실행

```bash
cd ~/workspace/gridlock
python3 -m pytest tests/ -q            # 전체 테스트
python3 -m gridlock.cli snap in.png -o out.png --report report.json --deterministic-png
python3 -m gridlock.cli pixelize in.png --size 32 -o out.png
python3 -m gridlock.cli bench --split evaluation --out reports/bench.json
python3 -m gridlock.cli serve --port 0  # 로컬 콕핏 (URL의 #token= 을 브라우저로)
python3 scripts/check_licenses.py      # 카피레프트 0건 감사
python3 scripts/baseline_compare.py    # P0.2 베이스라인 비교 (proper-pixel-art 2.0.0)
python3 scripts/perf_budget.py         # M2 성능 예산 p95
```

## 구조

| 모듈 | 내용 |
| :--- | :--- |
| `gridlock/rng.py` | SplitMix64 결정론 RNG |
| `gridlock/color_space.py`, `color_arr.py` | OKLab/OKLCH, CSS Color 4 §13.2.1 감마맵, numpy 벡터판 |
| `gridlock/png_io.py` | 자체 indexed PNG(stored DEFLATE) + `GLSD1` Semantic Digest |
| `gridlock/preprocess.py` | A0: 헤더 선검사·상한, 알파/체커/단색 배경 판정 |
| `gridlock/grid_recover.py` | A1: 프로파일, 수축 정규화, 정수경계 DP + MDL λ_cell |
| `gridlock/sampler.py` | A2: 면적 가중, 알파 히스테리시스, 리더 클러스터링, 가중 중앙값 |
| `gridlock/palette.py` | A3: K-Means++, 완전연결 병합, OKLCH 램프, 프리셋 파서, 바이어 디더 |
| `gridlock/topology.py` | A4 정리(재색칠 후 불변), A5 Sel-out(단조 재탐색) |
| `gridlock/pipeline.py` | Stage A 오케스트레이션·진단 리포트 |
| `gridlock/bench/` | P0.1 생성기(원본 40, 손상 16종), 지표, 캘리브/평가 분리 |
| `gridlock/server/` | M2 FastAPI 콕핏: 허용목록·#token 교환·If-Match·WS Origin·잡 영속화 |
| `gridlock/stage_b.py` | M3 Mode A-Sheet, 게이트 8종, 신장 보정, 패커, Aseprite JSON |
| `gridlock/cli.py` | snap/pixelize/bench/serve, 종료 코드 0/2/3/4/5 |

## 리포트

- `reports/m0_baseline_comparison.md` — P0.2 비교
- `reports/m0_baseline.json`
- `reports/m2_perf.json` — 성능 예산 실측
- `reports/milestone_report.md` — M0~M3 게이트 요약
