# Contributing to AEGIS Cloud-Bridge

AEGIS Cloud-Bridge is a PUNKS project maintained by [@punksm4ck](https://github.com/punksm4ck).
Contributions are welcome — bugs, hardening patches, and well-scoped feature additions.

## Standards

This project follows strict engineering standards. All contributions must meet them:

- **No `shell=True`** in any subprocess call
- **Atomic writes** for all file output (`mkstemp → os.replace`)
- **Input validation** before any filesystem or subprocess operation
- **No hardcoded paths** — use `Path.home()` / environment variables
- **Thread safety** — Qt signals for cross-thread communication; no direct widget access from worker threads
- **No truncation, no placeholders** — complete runnable code only
- **PyQt6 only** — no PyQt5 / PySide6 compatibility shims

## Reporting Bugs

Open an issue with:
- AEGIS version (`v3.0.0-PHALANX` etc.)
- OS and Python version
- Steps to reproduce
- Actual vs. expected behavior
- Relevant `journalctl --user -u aegis-*.service` output if applicable

## Pull Requests

1. Fork the repo
2. Create a branch: `git checkout -b fix/short-description`
3. Make your changes — complete, tested, no placeholders
4. Commit with a descriptive message following the style in `CHANGELOG.md`
5. Open a PR against `main` with a clear description of what changed and why

## Security Issues

See [SECURITY.md](SECURITY.md) — do not open public issues for vulnerabilities.
