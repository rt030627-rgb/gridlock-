# GridLock v0.5.7 — CJK 파일명 · 배경 제거 토글 · 배경 지우개 · 활 구멍 HITL

- **날짜**: 2026-12-21
- **요청**: Windows 실기 마무리 3건 — (1) 한국어/CJK 파일명 cp949 깨짐·오류 (2) 배경 하늘 투명 양방향(`배경 제거` 토글 + 1클릭 매직 완드) (3) 활 안쪽 흰 구멍 `enclosed_bg_holes` A0 HITL 4번째 제안
- **제약**: 기존 엔진·A1~A4 기본 경로 무변경, 골든 168건 **0 diff**, Gate A1 8/8, Gate A2 0.8828 / aligned 0.8109, `1×` Indexed PNG(`mode=P`, `tRNS=0`), `check_licenses.py` 0 copyleft, 자동 삭제 금지, 4개 국어 i18n 패리티

## 테스트 산수

| 항목 | 값 |
|---|---|
| v0.5.6 총수 | 282 passed (0 skipped, playwright 설치 환경) |
| v0.5.7 신규 (`tests/test_v057.py`) | **14** |
| 현재 총수 | **296 passed · 0 skipped · 0 failed** (100.00s) |

신규 14건:
1. `test_cjk_filename_upload_export_roundtrip` ×3 — `기사_걷기.png` / `騎士.png` / `骑士.png`: 업로드 → PNG·`.gpl`·ZIP·Sheet ZIP 내보내기, `Content-Disposition` RFC 5987(`filename` ASCII 폴백 + `filename*=UTF-8''…`, latin-1 안전), ZIP `namelist()` UTF-8 + 플래그 `0x800`, `sheet.json` UTF-8, CJK 프레임 이름
2. `test_content_disposition_helper_and_ascii_fallback` — `filename_safety` 헬퍼 단위
3. `test_cp949_stdout_guard_does_not_crash` — `PYTHONIOENCODING=cp949` 서브프로세스에서 `ensure_utf8_stdio()` 후 한글 출력 rc 0
4. `test_bg_remove_off_keeps_image_opaque_and_cache_key_changes` — `bg_remove=off` → A0 `bg_mode="off"`·배경 투명률 0, 캐시 키 변경
5. `test_bg_remove_is_isolated_per_frame` — 프레임별 파라미터 격리
6. `test_magic_wand_erases_region_and_undo_restores` — `/a0-wand` 클릭 → 투명 마스크 추가·히스토리 1·Undo 원복
7. `test_magic_wand_out_of_range_and_bad_coords_are_400` — 범위 밖·비정수 400, 이미지 없음 404
8. `test_magic_wand_is_isolated_per_frame` — 시트 프레임에서도 원본 크기로 좌표 검증, 다른 프레임 불변
9. `test_enclosed_bg_holes_detected_and_not_auto_applied` — 도넛/활 구멍 합성 이미지에서만 감지, 자동 미삭제, 실캐릭터 오탐 0
10. `test_enclosed_bg_holes_apply_ignore_undo_roundtrip` — 적용/무시/프레임별 무시 기억/Undo
11. `test_i18n_v057_keys_parity_and_placeholders` — 163키 × 4개 언어 키·`{...}` 패리티
12. `test_static_ui_v057_hooks` — `index.html`의 `#bg-remove-toggle`·`#wand-toggle`, `app.js` 훅

## 골든·게이트 무퇴행

| 검증 | 결과 |
|---|---|
| `check_golden.py --check` | **168 cases, 0 diff** (27.9s) |
| Gate A2 `gate_a2_eval.py` | `grid_exact_mean` **0.8828**, `aligned_accuracy_mean` **0.8109** (16 categories) |
| Gate A1 clean_nearest | **8/8** (`test_clean_gate_a1_accuracy` 통과) |
| `check_licenses.py` | **0 copyleft** (23 packages audited) |
| `check_version.py --tag v0.5.7` | OK (pyproject 0.5.7 = `__init__` 0.5.7) |

## 변경 내용 (파일별)

### 1. 파일명·인코딩
- `gridlock/filename_safety.py` — `ascii_fallback()`, `content_disposition()` (RFC 5987), `ensure_utf8_stdio()`
- `gridlock/server/app.py` — `/export`·`/api/projects/{pid}/sheet/export` 헤더를 `content_disposition()`로 교체
- `gridlock/server/studio.py` — 텍스트 저장 전부 `encoding="utf-8"`; `export_base_name()` (업로드 파일 줄기가 실제 이름이면 그걸, generic이면 pid); `build_export_zip()`(비ASCII 이름 `flag_bits |= 0x800`)
- `gridlock/server/sheet.py` — ZIP을 `build_export_zip`로 위임
- `gridlock/cli.py`, `gridlock/batch.py` — `main()`/`write_report()`에서 `ensure_utf8_stdio()`, 리포트 `encoding="utf-8"`

### 2. `bg_remove` 토글
- `gridlock/server/frames.py` — `_default_params()["bg_remove"] = "auto"`
- `gridlock/server/cache.py` — `bg_remove_mode()`, `frame_key(..., bg_remove=None)`에 `"bg_remove"` 포함, `key_matches()` 비교(저장값 없으면 `"auto"` 호환)
- `gridlock/server/studio.py` — `get_a0(..., bg_remove="auto")`: `off`면 `fg=ones`·`bg_mode="off"`; `handle_preview`가 body/state에서 읽어 캐시 키·A0·`params`에 전달
- `gridlock/server/app.py` — `_render_after_hitl` body에 `bg_remove`

### 3. 매직 완드
- `gridlock/preprocess.py` — `wand_region(rgba, x, y, delta_e=0.08)`: `_bg_passable` + `_flood_fill_bool` 4-연결
- `gridlock/server/studio.py` — `apply_wand(store, pid, fid, x, y, delta_e)`: 마스크 갱신 → `hitl.push_applied(kind="magic_wand")`
- `gridlock/server/hitl.py` — `WAND_KIND="magic_wand"`
- `gridlock/server/app.py` — `POST /api/projects/{pid}/frames/{fid}/a0-wand` (x/y 정수 필수, `delta_e` 0~0.5, 범위 밖 400, 이미지 없음 404, 이미지 크기는 state에 없으면 원본에서 읽음)

### 4. `enclosed_bg_holes`
- `gridlock/preprocess.py` — `_detect_enclosed_bg_holes(rgba, a0, tau=0.06, min_frac=0.002, max_frac=0.15)`: `bg_mode=="solid"`만, 배경 평균색 OKLab ΔE ≤ tau, `fg`에 속하고 경계 미접촉인 4-연결 컴포넌트, 전경의 0.2%~15%만. `detect_a0_suggestions`에서 `floor_reflection` 뒤에 호출
- `gridlock/server/hitl.py` — `KINDS`에 `"enclosed_bg_holes"`

### 5. Studio UI·i18n
- `gridlock/server/static/index.html` — `#bg-remove-toggle`, `#wand-toggle`
- `gridlock/server/static/js/app.js` — `state.bgRemove`·`state.wandOn`, `previewPayload.bg_remove`, `renderBgRemoveToggle/toggleBgRemove`, `renderWandToggle/toggleWand/wandClick/wandAt`(pointerdown에서 완드 우선, 마스크와 상호 배타), `hitlLabel` 4번째 라벨, `snapshotFrameUi/restoreFrameUi/resetImageState`에 `bgRemove`, `downloadName(cd, fallback)`로 `filename*=` 우선 저장
- `gridlock/server/static/js/i18n.js` — 10키 × EN/KO/JA/ZH 추가 → **163키**
