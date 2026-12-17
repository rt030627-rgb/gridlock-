"""GridLock desktop app entry point (A-19, PyInstaller).

Launched by the PyInstaller ``EXE`` (Windows/Linux) or ``BUNDLE`` (macOS).
Responsibilities:

* ``multiprocessing.freeze_support()`` first, for frozen multiprocessing;
* redirect ``sys.stdout`` / ``sys.stderr`` (None under a windowed build) to
  ``~/.gridlock/logs/app.log`` with a 2 MB x 3 rotating handler;
* single-instance lock at ``~/.gridlock/app.lock`` (stale locks are reclaimed);
* package mode: if the native webview cannot start, show a native message box
  with the runtime hint and the log path — never fall back to a browser;
* ``--smoke-test <result.json>``: headless server smoke test, exit 0/1.
"""

from __future__ import annotations

import multiprocessing

multiprocessing.freeze_support()

import argparse  # noqa: E402
import json  # noqa: E402
import logging  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

APP_TITLE = "GridLock"
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 3


def _ensure_import_path() -> None:
    """When run as a plain script (not frozen), make the repo root importable."""
    if getattr(sys, "frozen", False):
        return
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def _app_dir() -> Path:
    return Path.home() / ".gridlock"


def _log_path() -> Path:
    return _app_dir() / "logs" / "app.log"


def _setup_logging() -> None:
    """Send stdout/stderr into a rotating log file (a windowed build has None)."""
    import logging
    from logging.handlers import RotatingFileHandler

    log_path = _log_path()
    log_path.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_path, maxBytes=LOG_MAX_BYTES,
                                  backupCount=LOG_BACKUPS, encoding="utf-8")
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    handler.setFormatter(fmt)

    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)

    class _StreamToLog:
        def __init__(self, level):
            self._level = level
            self._buf = ""

        def write(self, text):
            if not text:
                return 0
            self._buf += str(text)
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if line.strip():
                    logging.getLogger("gridlock.stdout").log(self._level, line)
            return len(text)

        def flush(self):
            if self._buf.strip():
                logging.getLogger("gridlock.stdout").log(self._level, self._buf)
            self._buf = ""

        def isatty(self):
            return False

    if sys.stdout is None:
        sys.stdout = _StreamToLog(logging.INFO)
    if sys.stderr is None:
        sys.stderr = _StreamToLog(logging.ERROR)


def _unblock_command(folder: str) -> str:
    """PowerShell one-liner that clears Zone.Identifier (Mark-of-the-Web) recursively."""
    return f'Get-ChildItem -Path "{folder}" -Recurse | Unblock-File'


def _is_motw_error(exc: BaseException) -> bool:
    """True when a failed webview start looks like a blocked Python.Runtime.dll (MotW)."""
    text = f"{type(exc).__name__}: {exc}"
    return "Python.Runtime" in text or "LoadLibrary" in text or "Zone.Identifier" in text


def _motw_message(folder: str, log_path: str) -> str:
    return (
        "GridLock이 Python.Runtime.dll을 불러오지 못했습니다.\n"
        "대부분 압축 파일에 붙은 '차단(Mark-of-the-Web)' 때문입니다.\n\n"
        "해결 방법 (둘 중 하나):\n"
        "  1) ZIP 파일 속성 → '차단 해제'에 체크 → 다시 압축 풀기\n"
        "  2) PowerShell에서 아래 명령 실행 후 다시 시작:\n\n"
        f"{_unblock_command(folder)}\n\n"
        f"압축을 푼 폴더: {folder}\n"
        f"로그: {log_path}"
    )


def _message_box(title: str, text: str) -> None:
    """Native message box for startup failures (best effort, never raises)."""
    try:
        if sys.platform == "win32":
            import ctypes

            ctypes.windll.user32.MessageBoxW(0, text, title, 0x10)  # MB_ICONERROR
            return
        if sys.platform == "darwin":
            import subprocess

            script = ("display alert " + _applescript_str(title) + " message "
                      + _applescript_str(text) + " as critical")
            subprocess.run(["osascript", "-e", script], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    except Exception:
        pass
    try:
        print(f"{title}: {text}", file=sys.stderr, flush=True)
    except Exception:
        pass


def _applescript_str(s: str) -> str:
    return '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'


# --- single instance ----------------------------------------------------------

class InstanceLock:
    """PID lock at ~/.gridlock/app.lock; stale locks are reclaimed."""

    def __init__(self, path: Path | None = None):
        self.path = path or (_app_dir() / "app.lock")
        self.acquired = False

    @staticmethod
    def _pid_alive(pid: int) -> bool:
        if pid <= 0:
            return False
        try:
            if sys.platform == "win32":
                import ctypes

                PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
                h = ctypes.windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
                if not h:
                    return False
                code = ctypes.c_ulong()
                ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
                ctypes.windll.kernel32.CloseHandle(h)
                return code.value == 259  # STILL_ACTIVE
            os.kill(pid, 0)
            return True
        except (OSError, ValueError):
            return False

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(str(self.path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                with os.fdopen(fd, "w") as fh:
                    fh.write(str(os.getpid()))
                self.acquired = True
                return True
            except FileExistsError:
                try:
                    old = int(self.path.read_text().strip() or "0")
                except (OSError, ValueError):
                    old = 0
                if old and old != os.getpid() and self._pid_alive(old):
                    return False
                # stale lock: remove and retry once
                try:
                    self.path.unlink()
                except OSError:
                    return False
        return False

    def release(self) -> None:
        if self.acquired:
            try:
                if self.path.read_text().strip() == str(os.getpid()):
                    self.path.unlink()
            except OSError:
                pass
            self.acquired = False


def _boot_marker() -> None:
    """Best-effort early breadcrumb written before anything else can fail.

    A windowed PyInstaller build has no console: if the frozen process dies
    before the log handler exists, the only evidence is this file.
    """
    try:
        p = _app_dir() / "logs" / "boot.log"
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} pid={os.getpid()} frozen={getattr(sys, 'frozen', False)} argv={sys.argv[1:]!r}\n")
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    _boot_marker()
    _setup_logging()
    parser = argparse.ArgumentParser(prog="GridLock", add_help=True)
    parser.add_argument("--smoke-test", metavar="RESULT_JSON", default=None,
                        help="run the headless smoke test and write the result JSON")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--project", default=None)
    args, _unknown = parser.parse_known_args(argv if argv is not None else sys.argv[1:])

    _ensure_import_path()
    frozen = bool(getattr(sys, "frozen", False))

    if args.smoke_test:
        from gridlock.server.smoke import run_smoke_test

        return run_smoke_test(args.smoke_test)

    lock = InstanceLock()
    if not lock.acquire():
        _message_box(APP_TITLE, "GridLock이 이미 실행 중입니다.\n\n"
                     "열려 있는 GridLock 창을 먼저 닫아 주세요.")
        return 0
    try:
        from gridlock.server.app import serve

        try:
            rc = serve(port=args.port, no_browser=True, project_dir=args.project,
                       app_mode=True, allow_browser_fallback=not frozen)
        except RuntimeError as e:
            if frozen and _is_motw_error(e):
                _message_box(APP_TITLE, _motw_message(
                    str(Path(sys.executable).resolve().parent), str(_log_path())))
                return 1
            raise
        if rc != 0 or frozen:
            # In package mode a failed native window is an error worth showing;
            # serve() already returned 1 when the webview failed (allow_fallback=False).
            if rc != 0:
                _message_box(APP_TITLE,
                             "GridLock 창을 열지 못했습니다.\n\n"
                             "Windows에는 WebView2 런타임, macOS에는 최신 Safari/WebKit이 필요합니다.\n"
                             "자세한 내용은 로그에서 확인하세요:\n" + str(_log_path()))
        return rc
    finally:
        lock.release()


def _run_cli() -> int:
    """Run main(), record any crash to the log, and never hang on a modal dialog."""
    try:
        return main()
    except SystemExit:
        raise
    except BaseException:
        import traceback

        tb = traceback.format_exc()
        try:
            _setup_logging()
            logging.getLogger("gridlock.crash").error("fatal: %s", tb)
        except Exception:
            pass
        try:
            p = _app_dir() / "logs" / "crash.log"
            p.parent.mkdir(parents=True, exist_ok=True)
            with open(p, "a", encoding="utf-8") as fh:
                fh.write(tb + "\n")
        except Exception:
            pass
        # If this was a smoke-test run, leave a machine-readable failure behind.
        for i, a in enumerate(sys.argv):
            if a == "--smoke-test" and i + 1 < len(sys.argv):
                try:
                    from pathlib import Path as _P
                    _P(sys.argv[i + 1]).write_text(
                        json.dumps({"ok": False, "steps": {}, "errors": [tb[-2000:]]}),
                        encoding="utf-8")
                except Exception:
                    pass
        return 1


if __name__ == "__main__":
    sys.exit(_run_cli())
