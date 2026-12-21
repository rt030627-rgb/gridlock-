# GridLock v0.5.8 — 결과 도트 클릭 → 팔레트 스와치 하이라이트

- **날짜**: 2026-12-21
- **요청**: 결과(After) 캔버스에서 도트 클릭 → 우측 팔레트의 해당 스와치 즉시 선택·하이라이트 (캔버스 ↔ 팔레트 연동)
- **제약**: 코어 엔진(A0~A4) 무변경, 골든 168건 **0 diff**, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109, `1×` Indexed PNG(`mode=P`, `tRNS=0`), `check_licenses.py` 0 copyleft, 4개 국어 i18n 패리티

## 테스트 산수

| 항목 | 값 |
|---|---|
| v0.5.7 총수 | 296 passed (0 skipped) |
| v0.5.8 신규 (`tests/test_v058.py`) | **5** |
| 현재 총수 | **301 passed · 0 skipped · 0 failed** (117.81s) |

신규 5건:
1. `test_e2e_click_dot_highlights_swatch_and_esc_clears` — After 뷰에서 주황 도트(18,18) 클릭 → `pickedIdx = oi+1`, `.swatch.picked[data-idx]`, `#palette-selected`에 `#idx · #hex`, `Esc` → 해제
2. `test_e2e_transparent_dot_frame_switch_and_modes` — 투명 픽셀 `#0`·"투명", Before 뷰 무시, 30px 드래그 무시, 마스크/완드 모드 비간섭(마스크는 자체 토글), 프레임 전환 시 해제
3. `test_e2e_split_right_side_picks_left_side_ignored` — Split 왼쪽(Before) 무시, 오른쪽(After)만 픽
4. `test_i18n_v058_keys_parity_and_placeholders` — 165키 × 4개 언어, `{idx}`·`{hex}` 패리티
5. `test_static_ui_v058_hooks` — `#palette-selected`, 핵심 함수/키/`" picked"`, `.swatch.picked` CSS, app.js 한글 리터럴 없음

## 골든·게이트 무퇴행

| 검증 | 결과 |
|---|---|
| `check_golden.py --check` | **168 cases, 0 diff** (30.2s) |
| Gate A2 | `grid_exact_mean` **0.8828**, `aligned_accuracy_mean` **0.8109** |
| Gate A1 clean_nearest | **8/8** |
| `check_licenses.py` | **0 copyleft** |
| `check_version.py --tag v0.5.8` | OK |

## 변경 내용

- **`gridlock/server/static/js/app.js`**
  - `state.pickedIdx`, `state.pickCanvas`, `state._clickStart`
  - `draw()`: 셀 채우기 직후 격자선·마스크를 얹기 전 `after` 캔버스를 `state.pickCanvas`로 복사(오프스크린 깨끗한 결과)
  - `hexRgb()`, `nearestPaletteIndex()`, `applyPickAt(x,y)` (alpha 0 → 0, 아니면 완전 일치/최소 거리), `pickClick(e)` (wandOn/maskOn/before 뷰/Split 왼쪽 무시), `clearPick()`
  - `pointerdown`에서 `_clickStart` 기록, `pointermove`에서 이동 > 4px면 moved, `pointerup`에서 순수 클릭일 때만 `pickClick`
  - `renderPalette()`: 스와치 `dataset.idx`, `.picked` 클래스, `scrollIntoView({block:"nearest"})`, `renderPaletteSelected()`
  - `resetImageState`, `selectSheetFrame`, `Escape` 키, 팔레트 undo/redo에서 픽 초기화
- **`gridlock/server/static/index.html`**: `<p id="palette-selected" class="palette-selected" hidden></p>`
- **`gridlock/server/static/styles.css`**: `.swatch.picked`(outline accent-2, scale 1.15), `.palette-selected`
- **`gridlock/server/static/js/i18n.js`**: `palette.selectedHex`, `palette.selectedTransparent` × 4개 국어 → 165키
- **문서**: README 4개 국어(301 passed, v0.5.8 절), `SPEC_AMENDMENTS.md` v0.5.8 절, `reports/v058_report.md`
