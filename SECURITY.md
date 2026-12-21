# Security Policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private vulnerability reporting on this repository (Security → Report a vulnerability) or contact the maintainer via the repository's Issues page asking for a private channel. Include steps to reproduce and the affected version/commit.

## Security model (local studio)

GridLock is an **offline, local-only** tool. Its optional web studio (`gridlock serve` / `gridlock app`) is designed for a single user on one machine:

- **Loopback only.** The uvicorn server binds `127.0.0.1` on a port in 45100–45199. There is no LAN or public exposure.
- **Host / Origin checks.** Requests must carry a `Host` of `127.0.0.1:<port>` or `localhost:<port>`; state-changing requests and WebSocket handshakes must have a matching `Origin` (non-browser `Authorization: Bearer` clients are exempt from Origin).
- **One-time session token.** The server prints a URL with a `#token` fragment. The page exchanges it once for an `HttpOnly; SameSite=Strict` session cookie (rate-limited to 10 attempts/min). The token is burned after one use.
- **Static allow-list.** Only `index.html`, `styles.css` and `js/*.js` are served; path traversal and any other file are 404.
- **Optimistic concurrency.** State-changing endpoints require `If-Match: "<revision>"`; a mismatch returns 409 with the current revision.
- **Input limits.** Uploads are capped at 32 MB and 16,000,000 pixels; images are decoded locally with Pillow (no network, no external AI).
- **No remote code.** The front end is vanilla JS with no CDN or third-party scripts.

### Out of scope for research

- **No AI / network backend.** GridLock runs fully offline; there is no model or cloud call to attack.
- **Inputs the user chose to open.** A hostile image the user deliberately loaded is a regular bug (please open a `quality_case` issue), not a vulnerability.

## Dependency policy

Core dependencies are Pillow and numpy only (MIT / BSD / Apache-2.0). `scripts/check_licenses.py` audits the full dependency closure and must report **0 copyleft** packages; a PR that adds a GPL/LGPL/AGPL (or otherwise copyleft) dependency is rejected.

## Supported versions

Security fixes land on the latest release line (currently **v0.5.8**) and `main`. Please include the version or commit in a report.

Reports about the model/AI backend do not apply — there is none. Out-of-scope: attacks that require an already-compromised local machine, or a hostile local user who can read the printed `#token` fragment URL.
