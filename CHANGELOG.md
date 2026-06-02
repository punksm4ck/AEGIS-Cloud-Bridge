# AEGIS Cloud-Bridge · Changelog

All notable changes to AEGIS Cloud-Bridge are documented in this file.
Format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

---

## [3.0.0-PHALANX] — 2026-06-01

### ⚡ Core Architecture — Complete Rewrite

#### Added
- **`aegis_proxy_stub.py`** — production-grade embedded HTTP reverse proxy daemon
  replacing the fragile `sleep infinity` ExecStart stub
- **`ThreadingMixIn`** server — one thread per captured request; slow upstream
  calls never block concurrent traffic capture
- **`Type=notify` systemd integration** — stub signals `READY=1` via `sd_notify()`
  before systemd marks the service active; eliminates startup race conditions
- **`WatchdogSec=30`** — stub emits `WATCHDOG=1` keepalive every 15s; systemd
  auto-restarts if the process dies silently
- **Three intercept modes**: Inspect (capture + AEGIS response page), Forward
  (capture + proxy to upstream + relay response), Mirror (capture + 200 OK)
- **Unix domain socket IPC** (`/tmp/aegis_ipc.sock`) — all stub instances emit
  structured JSON telemetry to the GUI in real time
- **`IPCServer`** class — dedicated daemon thread running a Unix socket server,
  routing JSON packets into the Qt event loop via `pyqtSignal`
- **`IPCEmitter`** in stub — fire-and-forget, thread-safe, never crashes if GUI
  is not running
- **`atomic_write_text()` / `atomic_write_json()`** — all config and service file
  writes use `mkstemp → os.replace` (POSIX-atomic); no partial writes on disk
- **`InterceptRecord`** — tracks deployment name, port, upstream, start time,
  and live packet count per active intercept session
- **`InterceptTable`** — live Active Intercepts tab with age and packet count
  refreshed every 2 seconds
- **`AegisConsole`** — custom `QTextEdit` subclass with per-level colored output
  (system/success/error/warn/info/inspect) and 5000-line rolling buffer
- **Input validation throughout** — `validate_deployment_name()`, `validate_port()`,
  `validate_upstream()` applied to all user inputs before any filesystem or
  subprocess operation
- **No `shell=True` anywhere** — all subprocess invocations use list form;
  full shell injection surface eliminated
- **Intercepts survive GUI close** — systemd services keep running after the
  orchestrator exits; reconnect and manage via Active Intercepts tab
- **`KubeWorker.abort()`** — in-progress cluster scans can be cancelled
- **`--skip-minikube` / `--skip-mirrord`** flags in `aegis_cluster_bootstrap.sh`
- **Architecture detection** in bootstrap (`x86_64` / `arm64`)
- **`loginctl enable-linger`** check and auto-enable in bootstrap
- **`set -euo pipefail`** on all shell scripts; all variable expansions quoted
- **Atomic writes** in `aegis_daemonizer.sh` via `mktemp → mv`
- **Port range validation** (1024–65535) in daemonizer
- **Deployment name regex** (`^[a-zA-Z0-9][a-zA-Z0-9\-]{0,62}$`) validated in
  both Python and shell

#### Changed
- Orchestrator rebuilt from scratch; all v2 code superseded
- `QTableWidget.SelectionMode` upgraded to `ExtendedSelection` for multi-pod ops
- systemd service `Type` changed from `simple` to `notify`
- `AEGIS_SOCK` environment variable replaces hardcoded socket path
- Status bar updated to reflect live intercept count
- Tab index 2 is now Live Payload Inspector (was telemetry in v1)

#### Removed
- `sleep infinity` dummy ExecStart command
- Hardcoded `/home/tsann` paths (all replaced with `Path.home()` / `$HOME`)
- Direct HTTP server in orchestrator main process (moved to stub)
- `SnifferSignal` / `AegisSnifferHandler` from orchestrator (now in stub)

#### Security
- Eliminated all `shell=True` subprocess calls
- Added deployment name allowlist regex to prevent path traversal
- Port range enforcement prevents privileged port binding
- Upstream URL scheme validation (`http://` / `https://` only)
- Atomic file writes prevent partial config states

---

## [2.0.0] — 2026-05-XX

### Added
- Native payload sniffer engine (`AegisSnifferHandler`, `SnifferSignal`)
- Internal HTTP server on port 9999 bound to `127.0.0.1`
- Live Payload Inspector tab (blue-tinted console)
- Multi-pod selection via `ExtendedSelection`
- Default port pre-filled to 9999
- Auto-route to internal sniffer when no command specified

### Changed
- `sleep infinity` used as ExecStart stub (replaced in v3)
- Single-pod selection upgraded to multi-pod

---

## [1.0.0] — 2026-05-XX

### Added
- Initial release: AEGIS Cloud-Bridge v1
- PyQt6 GUI orchestrating mirrord traffic interception
- Topology Discovery tab via `kubectl get pods`
- Traffic Interception & Injection tab
- mirrord JSON config generation
- systemd user service generation and management
- `aegis_daemonizer.sh` standalone installer
- `aegis_cluster_bootstrap.sh` minikube + mirrord installer
- `aegis_wizard.py` setup wizard (dependency verification, tool install, cluster connect)
- Live Telemetry tab
