"""v0.5.9: user-facing upload/preview error bodies shared by the HTTP server
and the Pyodide web bridge (no FastAPI dependency here)."""

from __future__ import annotations

# A-18: user-facing upload error messages (plain text for the studio toast)
UPLOAD_ERRORS = {
    "E_INPUT_TOO_LARGE": "파일이 너무 커요 (최대 32MB · 1600만 픽셀).",
    "E_INPUT_ANIMATED": "움직이는 이미지는 아직 지원하지 않아요 — 정지 프레임으로 저장해 주세요.",
    "E_INPUT_FORMAT": "지원하지 않는 이미지 형식이에요 (PNG · JPEG · WebP만 됩니다).",
    "E_INPUT_CMYK": "CMYK 이미지는 지원하지 않아요 — RGB로 변환해 주세요.",
    "E_BAD_REQUEST": "이미지를 읽지 못했어요. 파일이 깨졌거나 이미지가 아닐 수 있어요.",
    "E_BAD_GRID_OVERRIDE": "격자 값이 올바르지 않아요 — 셀 크기는 1px 이상, 칸 수는 1~1024 사이여야 해요.",
    # v0.4.2: the high-res Snap 6 s budget was mapped to the generic broken-file
    # message; it now says what happened and points at Pixelize.
    "E_HIGH_RES_SNAP": "고해상도 이미지는 Snap 분석 시간(6초)을 넘겼어요. Pixelize 모드로 바로 변환해 보세요.",
    # v2.5 item 3: dense noise/periodic grid hit the Stage A time cap.
    "E_DENSE_GRID_BUDGET": "격자가 너무 빽빽해(노이즈·주기 패턴) 분석 시간 상한을 넘겼어요. pitch를 키워 칸 수를 65,536 미만으로 줄이거나 Pixelize 크기를 255 이하로 낮춰 보세요.",
}


def upload_error_body(code: str, detail: str = "", budget: dict | None = None) -> dict:
    msg = UPLOAD_ERRORS.get(code, UPLOAD_ERRORS["E_BAD_REQUEST"])
    if code == "E_DENSE_GRID_BUDGET" and budget and budget.get("hint"):
        msg = str(budget["hint"])
    if detail and code not in UPLOAD_ERRORS:
        msg = f"{msg} ({detail[:120]})"
    body = {"error_code": code, "message": msg}
    if budget:
        # v2.5 item 3: a timeout carries its reason (phase, budget_s, elapsed_s, grid)
        body["budget"] = budget
    return body
