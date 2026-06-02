# ⬡ AEGIS Cloud-Bridge

**Enterprise Microservice Intercept Orchestrator**
`v3.0.0-PHALANX` · Linux (Kubuntu / Ubuntu) · Python 3.10+ · PyQt6

> Run your local code as if it's inside the Kubernetes cluster —
> with full GUI orchestration, live payload inspection, and a
> production-grade embedded proxy daemon. No cloud deployments.
> No remote code changes. No `sleep infinity` hacks.

---

## What It Does

AEGIS Cloud-Bridge intercepts live traffic from a running Kubernetes pod and
redirects it to a local process on your machine — in real time, with zero
modifications to the remote service.

Built on top of [mirrord](https://mirrord.dev) as the intercept engine, AEGIS
wraps it in a full PyQt6 desktop orchestrator with:

- **Topology Discovery** — scan any namespace, enumerate pods with live status
- **Traffic Interception** — steal or mirror traffic from one or multiple pods simultaneously
- **Live Payload Inspector** — capture every HTTP request: method, path, headers, body
- **Active Intercept Manager** — track all running sessions with age and packet count
- **Embedded Proxy Daemon** — a real HTTP reverse proxy stub (`aegis_proxy_stub.py`)
  that mirrord/systemd launches instead of a dummy process
- **Unix IPC Telemetry** — stub instances stream structured JSON to the GUI over a Unix
  domain socket in real time

---

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Kubernetes Cluster                        │
│  ┌──────────────┐        ┌──────────────┐                  │
│  │  Pod: api-v2 │        │  Pod: worker │                  │
│  │  :80         │        │  :80         │                  │
│  └──────┬───────┘        └──────┬───────┘                  │
└─────────│────────────────────── │ ───────────────────────── ┘
          │  mirrord steal        │  mirrord steal
          ▼                       ▼
┌──────────────────────────────────────────────────────────────┐
│                 Osiris (Local Machine)                        │
│                                                              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  systemd --user                                       │   │
│  │  aegis-api-v2.service  ──► aegis_proxy_stub.py :9999 │   │
│  │  aegis-worker.service  ──► aegis_proxy_stub.py :9998 │   │
│  └──────────────────────┬───────────────────────────────┘   │
│                          │ JSON over Unix socket             │
│                          ▼ /tmp/aegis_ipc.sock              │
│  ┌──────────────────────────────────────────────────────┐   │
│  │  aegis_orchestrator.py  (PyQt6 GUI)                  │   │
│  │  ┌────────────────┐  ┌─────────────────────────────┐ │   │
│  │  │ Topology       │  │ Live Payload Inspector       │ │   │
│  │  │ Discovery      │  │ [METHOD] /path               │ │   │
│  │  │ ● api-v2       │  │ Headers: ...                 │ │   │
│  │  │ ● worker       │  │ Body: { "key": "value" }     │ │   │
│  │  └────────────────┘  └─────────────────────────────┘ │   │
│  └──────────────────────────────────────────────────────┘   │
└──────────────────────────────────────────────────────────────┘
```

**Flow:**
1. User selects pod(s) in Topology Discovery and clicks **ENGAGE INTERCEPT**
2. Orchestrator writes an atomic mirrord JSON config + systemd unit file per pod
3. systemd starts `aegis_proxy_stub.py` under mirrord — mirrord binds to the cluster
4. Stub signals `READY=1` via `sd_notify()` — service becomes active
5. Remote pod traffic hits the stub; stub captures it and emits JSON to the IPC socket
6. GUI's `IPCServer` reads the socket, routes packets to the Live Payload Inspector
7. Stub optionally forwards traffic to a local upstream (inspect or forward mode)

---

## File Structure

```
AEGIS-Cloud-Bridge/
├── aegis_orchestrator.py      # Main PyQt6 GUI — topology, intercept, telemetry
├── aegis_proxy_stub.py        # Embedded HTTP reverse proxy daemon (ExecStart target)
├── aegis_wizard.py            # First-run setup wizard (dependency install, cluster connect)
├── aegis_daemonizer.sh        # Standalone CLI service installer
├── aegis_cluster_bootstrap.sh # One-shot minikube + mirrord + deps installer
├── requirements.txt           # Python dependencies
├── CHANGELOG.md               # Full version history
├── LICENSE                    # MIT License
└── README.md                  # This file
```

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | ≥ 3.10 | 3.11+ recommended |
| PyQt6 | ≥ 6.6.0 | `pip install PyQt6` |
| kubectl | any | Must be in `PATH` and pointed at a cluster |
| mirrord | latest | Installed to `~/.local/bin/mirrord` |
| systemd | user session | `loginctl enable-linger $USER` required |
| Linux | Kubuntu / Ubuntu | Any systemd-based distro works |

---

## Quick Start

### 1. Bootstrap (first time only)

```bash
chmod +x aegis_cluster_bootstrap.sh
./aegis_cluster_bootstrap.sh
```

This installs minikube, kubectl (if missing), mirrord, verifies PyQt6, and enables
systemd user session linger. Skip components you already have:

```bash
./aegis_cluster_bootstrap.sh --skip-minikube --skip-mirrord
```

### 2. Install Python dependencies

```bash
pip install -r requirements.txt --break-system-packages
```

Or in a virtualenv:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Launch the orchestrator

```bash
python3 aegis_orchestrator.py
```

### 4. First-run wizard (optional)

```bash
python3 aegis_wizard.py
```

Walks through dependency verification, tool installation, and cluster connection
in a guided GUI workflow.

---

## Usage

### Topology Discovery

1. Select a namespace from the dropdown (or type a custom one)
2. Click **Synchronize Cluster Topology**
3. Pods populate the table with name, status, ready count, IP, and node

### Engaging an Intercept

1. Select one or more pods in the Topology table (`Ctrl+Click` for multi-select)
2. Switch to the **Traffic Interception** tab
3. Configure:
   - **Intercept Port** — local port the stub binds to (default: `9999`)
   - **Remote Pod Port** — the port mirrord steals from the remote pod (default: `80`)
   - **Upstream URL** — optional. If set, stub forwards captured traffic here and relays
     the response. Leave blank for Inspect Mode (stub responds with AEGIS capture page)
4. Click **⚡ ENGAGE INTERCEPT**

AEGIS generates the mirrord config, writes the systemd unit, starts the service,
and the Live Payload Inspector begins receiving traffic immediately.

### Stopping an Intercept

- Select the pod(s) and click **⏹ TERMINATE INTERCEPTS** — stops and disables the service
- Or use the **Active Intercepts** tab → **Terminate All Active Intercepts**
- **Note:** Intercepts survive GUI close. Services keep running until explicitly stopped.

### CLI Mode (no GUI)

Use `aegis_daemonizer.sh` to install and start an intercept directly from the terminal:

```bash
# Inspect mode (capture only)
./aegis_daemonizer.sh my-api 9999

# Forward mode (capture + proxy to local dev server)
./aegis_daemonizer.sh my-api 9999 80 http://localhost:3000

# With custom remote port
./aegis_daemonizer.sh my-worker 9998 8080
```

---

## Intercept Modes

| Mode | Upstream | Behavior |
|---|---|---|
| **Inspect** | *(blank)* | Captures request, responds with AEGIS intercept page. Remote client sees a 200. |
| **Forward** | `http://...` | Captures request, proxies to upstream, relays upstream response back to remote client. |

In both modes, full request telemetry (method, path, headers, body) streams to the
Live Payload Inspector tab in real time.

---

## Proxy Stub (`aegis_proxy_stub.py`)

The stub is a standalone daemon launched by mirrord/systemd as the `ExecStart` target.
It is **not** tied to the GUI — it runs independently and emits telemetry over a Unix
domain socket that the GUI listens on.

```
aegis_proxy_stub.py [OPTIONS]

Options:
  --port PORT           Local bind port (default: 9999, env: AEGIS_PORT)
  --deployment NAME     Deployment name for telemetry tagging (env: AEGIS_DEPLOYMENT)
  --upstream URL        Forward captured traffic here (env: AEGIS_UPSTREAM)
  --sock PATH           Unix socket path for IPC (default: /tmp/aegis_ipc.sock)
```

Key properties:
- **`ThreadingMixIn`** — one thread per request; concurrent captures never block each other
- **`Type=notify`** — signals systemd readiness via `sd_notify(READY=1)`
- **`WatchdogSec=30`** — emits keepalive every 15s; systemd auto-restarts on failure
- **Bounded body reads** — 32KB cap prevents memory exhaustion on large payloads
- **Fire-and-forget IPC** — if the GUI isn't running, telemetry is silently discarded;
  the proxy never crashes due to a missing socket consumer
- **Graceful shutdown** — handles `SIGTERM`/`SIGINT` cleanly, notifies systemd

---

## Security Notes

- **No `shell=True`** anywhere — all subprocess calls use list form; shell injection
  surface is fully eliminated
- **Input validation** — deployment names validated against `^[a-zA-Z0-9][a-zA-Z0-9\-]{0,62}$`;
  ports validated as integers in range 1024–65535; upstream URLs require `http://` or `https://`
- **Atomic writes** — all config and service files written via `mkstemp → os.replace`;
  no partial state on disk
- **IPC socket** bound to `/tmp/aegis_ipc.sock` — local machine only; no network exposure
- **Credentials** — kubeconfig path is passed as an environment variable; never hardcoded

---

## Troubleshooting

**`kubectl` not found**
```bash
export PATH="$HOME/.local/bin:$PATH"
# or install: sudo snap install kubectl --classic
```

**mirrord not found**
```bash
curl -fL https://github.com/metalbear-co/mirrord/releases/latest/download/mirrord_linux_x86_64 \
  -o ~/.local/bin/mirrord && chmod +x ~/.local/bin/mirrord
```

**Service fails to start / stays activating**
```bash
systemctl --user status aegis-<deployment>.service
journalctl --user -u aegis-<deployment>.service -n 50
```

**GUI receives no packets from stub**
```bash
# Verify IPC socket exists and stub is running
ls -la /tmp/aegis_ipc.sock
systemctl --user status aegis-<deployment>.service
```

**`loginctl enable-linger` requires sudo**
```bash
sudo loginctl enable-linger $USER
```

**PyQt6 import error**
```bash
pip install PyQt6 --break-system-packages
# or: sudo apt install python3-pyqt6
```

---

## vs. mirrord Native

| Feature | mirrord (native) | AEGIS Cloud-Bridge |
|---|---|---|
| Traffic steal / mirror | ✅ | ✅ (via mirrord) |
| Multi-pod simultaneous intercept | ❌ | ✅ |
| Live payload inspector | ❌ | ✅ |
| GUI topology browser | ❌ | ✅ |
| systemd service management | ❌ | ✅ |
| Intercepts survive process exit | ❌ | ✅ |
| Upstream forwarding / relay | ❌ | ✅ |
| Real-time IPC telemetry | ❌ | ✅ |
| CLI daemon installer | ❌ | ✅ (`aegis_daemonizer.sh`) |

---

## License

MIT License — © 2026 tsann / punksm4ck — PUNKS

See [LICENSE](LICENSE) for full terms.

---

<sub>AEGIS Cloud-Bridge · v3.0.0-PHALANX · PUNKS © tsann / punksm4ck</sub>
