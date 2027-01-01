"""Project store: atomic saves, revision counter, event log (undo/redo), jobs."""

from __future__ import annotations

import json
import os
import re
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

PROJECT_ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


class ProjectStore:
    """One project directory per id under the data root."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self._jobs: dict[str, dict[str, Any]] = {}
        self._load_jobs()

    # --- paths --------------------------------------------------------------
    def project_dir(self, pid: str) -> Path:
        if not PROJECT_ID_RE.match(pid):
            raise ValueError("bad project id")
        d = self.root / pid
        if d.resolve().parent != self.root.resolve():
            raise ValueError("path escape")
        return d

    # --- project meta -------------------------------------------------------
    def create(self, pid: str, meta: dict[str, Any] | None = None) -> dict[str, Any]:
        d = self.project_dir(pid)
        (d / "frames").mkdir(parents=True, exist_ok=True)
        (d / "history").mkdir(parents=True, exist_ok=True)
        (d / "jobs").mkdir(parents=True, exist_ok=True)
        (d / "export").mkdir(parents=True, exist_ok=True)
        pm = {"project_id": pid, "revision": 1, "created_at": time.time(), "palette_hex": [],
              "frames": []}
        if meta:
            pm.update(meta)
        _atomic_write(d / "project_meta.json", json.dumps(pm, ensure_ascii=False).encode())
        self._append_event(pid, {"type": "create", "revision": 1, "at": time.time()})
        return pm

    def read_meta(self, pid: str) -> dict[str, Any]:
        d = self.project_dir(pid)
        return json.loads((d / "project_meta.json").read_text(encoding="utf-8"))

    def write_meta(self, pid: str, meta: dict[str, Any]) -> None:
        d = self.project_dir(pid)
        _atomic_write(d / "project_meta.json", json.dumps(meta, ensure_ascii=False).encode())

    def bump_revision(self, pid: str) -> int:
        meta = self.read_meta(pid)
        meta["revision"] = int(meta.get("revision", 1)) + 1
        self.write_meta(pid, meta)
        return meta["revision"]

    # --- events (undo/redo) --------------------------------------------------
    def _append_event(self, pid: str, ev: dict[str, Any]) -> None:
        d = self.project_dir(pid)
        p = d / "history" / "events.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev, ensure_ascii=False) + "\n")

    def read_events(self, pid: str) -> list[dict[str, Any]]:
        p = self.project_dir(pid) / "history" / "events.jsonl"
        if not p.exists():
            return []
        out = []
        for ln in p.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                out.append(json.loads(ln))
        return out

    def append_event(self, pid: str, ev: dict[str, Any]) -> None:
        self._append_event(pid, ev)

    # --- frames --------------------------------------------------------------
    def save_frame(self, pid: str, fid: str, idx: bytes, palette_rgb: list[tuple[int, int, int]],
                   w: int, h: int) -> None:
        d = self.project_dir(pid) / "frames"
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / f"{fid}.idx", idx)
        _atomic_write(d / f"{fid}.json", json.dumps({"w": w, "h": h,
                                                      "palette": [list(c) for c in palette_rgb]}).encode())

    def load_frame(self, pid: str, fid: str):
        d = self.project_dir(pid) / "frames"
        meta = json.loads((d / f"{fid}.json").read_text(encoding="utf-8"))
        idx = (d / f"{fid}.idx").read_bytes()
        return idx, meta

    # --- palette / mask ------------------------------------------------------
    def save_palette(self, pid: str, hexes: list[str]) -> None:
        d = self.project_dir(pid)
        _atomic_write(d / "palette.json", json.dumps({"palette_hex": hexes}).encode())

    def load_palette(self, pid: str) -> list[str]:
        p = self.project_dir(pid) / "palette.json"
        if not p.exists():
            return []
        return json.loads(p.read_text(encoding="utf-8")).get("palette_hex", [])

    def save_mask(self, pid: str, fid: str, mask: bytes, w: int, h: int) -> None:
        d = self.project_dir(pid) / "masks"
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / f"{fid}.mask", mask)
        _atomic_write(d / f"{fid}.mask.json", json.dumps({"w": w, "h": h}).encode())

    def load_mask(self, pid: str, fid: str):
        d = self.project_dir(pid) / "masks"
        p = d / f"{fid}.mask"
        if not p.exists():
            return None
        return p.read_bytes(), json.loads((d / f"{fid}.mask.json").read_text(encoding="utf-8"))

    def clear_mask(self, pid: str, fid: str) -> None:
        d = self.project_dir(pid) / "masks"
        (d / f"{fid}.mask").unlink(missing_ok=True)
        (d / f"{fid}.mask.json").unlink(missing_ok=True)

    # --- uploaded source image (A-17 studio) ----------------------------------
    def save_source_image(self, pid: str, data: bytes, filename: str, mime: str) -> Path:
        d = self.project_dir(pid)
        p = d / "source"
        p.mkdir(parents=True, exist_ok=True)
        ext = Path(filename or "").suffix.lower()
        if ext not in (".png", ".jpg", ".jpeg", ".webp"):
            ext = ".png" if "png" in (mime or "") else ".jpg" if "jp" in (mime or "") else ".webp"
        target = p / f"source{ext}"
        for old in p.glob("source.*"):
            if old != target:
                old.unlink(missing_ok=True)
        _atomic_write(target, data)
        _atomic_write(p / "source.json", json.dumps({"filename": filename, "mime": mime,
                                                      "path": target.name}).encode())
        return target

    def source_image_path(self, pid: str) -> Path | None:
        p = self.project_dir(pid) / "source" / "source.json"
        if not p.exists():
            return None
        meta = json.loads(p.read_text(encoding="utf-8"))
        f = self.project_dir(pid) / "source" / meta.get("path", "")
        return f if f.exists() else None

    def save_stage_a(self, pid: str, state: dict[str, Any]) -> None:
        d = self.project_dir(pid)
        (d / "stage_a").mkdir(parents=True, exist_ok=True)
        _atomic_write(d / "stage_a" / "state.json", json.dumps(state, ensure_ascii=False).encode())

    def load_stage_a(self, pid: str) -> dict[str, Any] | None:
        p = self.project_dir(pid) / "stage_a" / "state.json"
        if not p.exists():
            return None
        return json.loads(p.read_text(encoding="utf-8"))

    def save_exported(self, pid: str, name: str, data: bytes) -> None:
        d = self.project_dir(pid) / "export"
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / name, data)

    # --- jobs ----------------------------------------------------------------
    def _load_jobs(self) -> None:
        for jf in self.root.glob("*/jobs/*.json"):
            try:
                j = json.loads(jf.read_text(encoding="utf-8"))
                if not isinstance(j, dict) or "job_id" not in j:
                    raise ValueError("job record has no job_id")
            except Exception:
                # 2027-01-01 safety sweep: a corrupt job file used to be skipped
                # silently (the job simply disappeared).  Keep a visible FAILED
                # record instead, with the corrupt file's name as the job id.
                j = {"job_id": jf.stem, "project_id": jf.parent.parent.name,
                     "kind": "unknown", "state": "FAILED", "error": "job_file_corrupt",
                     "payload": {}, "created_at": 0, "progress": 0}
            if j.get("state") == "RUNNING":
                j["state"] = "FAILED"
                j["error"] = "interrupted_by_restart"
                _atomic_write(jf, json.dumps(j).encode())
            self._jobs[j["job_id"]] = j

    def create_job(self, pid: str, kind: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        jid = uuid.uuid4().hex[:12]
        job = {"job_id": jid, "project_id": pid, "kind": kind, "state": "QUEUED",
               "payload": payload or {}, "created_at": time.time(), "progress": 0}
        self._jobs[jid] = job
        self._persist_job(job)
        return job

    def _persist_job(self, job: dict[str, Any]) -> None:
        d = self.project_dir(job["project_id"]) / "jobs"
        d.mkdir(parents=True, exist_ok=True)
        _atomic_write(d / f"{job['job_id']}.json", json.dumps(job, ensure_ascii=False).encode())

    def update_job(self, job_id: str, **kw) -> dict[str, Any]:
        job = self._jobs[job_id]
        job.update(kw)
        self._persist_job(job)
        return job

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        return self._jobs.get(job_id)

    def list_jobs(self, pid: str) -> list[dict[str, Any]]:
        return [j for j in self._jobs.values() if j["project_id"] == pid]
