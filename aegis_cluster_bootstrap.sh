#!/usr/bin/env bash
# ╔══════════════════════════════════════════════════════════════════╗
# ║  AEGIS CLUSTER BOOTSTRAP  ·  v3.0.0-PHALANX                   ║
# ║  One-shot minikube + mirrord + deps installer                   ║
# ║  PUNKS © tsann / punksm4ck                                     ║
# ╚══════════════════════════════════════════════════════════════════╝
#
# USAGE:
#   aegis_cluster_bootstrap.sh [--skip-minikube] [--skip-mirrord]

set -euo pipefail

SKIP_MINIKUBE=0
SKIP_MIRRORD=0

for arg in "$@"; do
    case "$arg" in
        --skip-minikube) SKIP_MINIKUBE=1 ;;
        --skip-mirrord)  SKIP_MIRRORD=1  ;;
        *) echo "Unknown flag: $arg" >&2; exit 1 ;;
    esac
done

log()  { printf '[%s] [BOOTSTRAP] %s\n' "$(date -u +%T)" "$*"; }
err()  { printf '[%s] [ERROR]     %s\n' "$(date -u +%T)" "$*" >&2; }
die()  { err "$*"; exit 1; }
ok()   { printf '[%s] [OK]        %s\n' "$(date -u +%T)" "$*"; }

BIN_DIR="${HOME}/.local/bin"
mkdir -p "$BIN_DIR"

# Ensure BIN_DIR is in PATH for this session
export PATH="${BIN_DIR}:${PATH}"

# ─── minikube ─────────────────────────────────────────────────────────────────
if [[ "$SKIP_MINIKUBE" -eq 0 ]]; then
    if command -v minikube &>/dev/null; then
        ok "minikube already installed: $(minikube version --short 2>/dev/null || echo 'unknown')"
    else
        log "Downloading minikube..."
        ARCH="$(uname -m)"
        case "$ARCH" in
            x86_64)  MINK_ARCH="amd64" ;;
            aarch64) MINK_ARCH="arm64" ;;
            *)        die "Unsupported architecture: $ARCH" ;;
        esac
        MINK_URL="https://storage.googleapis.com/minikube/releases/latest/minikube-linux-${MINK_ARCH}"
        curl -fL --retry 3 --retry-delay 2 "$MINK_URL" -o "${BIN_DIR}/minikube"
        chmod +x "${BIN_DIR}/minikube"
        ok "minikube installed: ${BIN_DIR}/minikube"
    fi

    log "Starting minikube cluster..."
    "${BIN_DIR}/minikube" start --force 2>&1 | tail -5 || die "minikube start failed"
    ok "minikube cluster running."
else
    log "Skipping minikube (--skip-minikube)"
fi

# ─── kubectl ──────────────────────────────────────────────────────────────────
if ! command -v kubectl &>/dev/null; then
    log "kubectl not found — installing via minikube kubectl..."
    "${BIN_DIR}/minikube" kubectl -- version --client 2>/dev/null || true
    ln -sf "$(${BIN_DIR}/minikube kubectl -- which kubectl 2>/dev/null)" "${BIN_DIR}/kubectl" 2>/dev/null || true
    ok "kubectl symlinked."
else
    ok "kubectl already installed: $(kubectl version --client --short 2>/dev/null | head -1)"
fi

# ─── mirrord ──────────────────────────────────────────────────────────────────
if [[ "$SKIP_MIRRORD" -eq 0 ]]; then
    if [[ -x "${BIN_DIR}/mirrord" ]]; then
        ok "mirrord already installed: ${BIN_DIR}/mirrord"
    else
        log "Downloading mirrord..."
        MIRRORD_URL="https://github.com/metalbear-co/mirrord/releases/latest/download/mirrord_linux_x86_64"
        curl -fL --retry 3 --retry-delay 2 "$MIRRORD_URL" -o "${BIN_DIR}/mirrord"
        chmod +x "${BIN_DIR}/mirrord"
        ok "mirrord installed: ${BIN_DIR}/mirrord"
    fi
else
    log "Skipping mirrord (--skip-mirrord)"
fi

# ─── Python deps check ────────────────────────────────────────────────────────
log "Checking Python environment..."
PYTHON_BIN="$(command -v python3 || true)"
[[ -n "$PYTHON_BIN" ]] || die "python3 not found — install Python 3.10+"
PY_VER="$("$PYTHON_BIN" -c 'import sys; print(f"{sys.version_info.major}.{sys.version_info.minor}")')"
log "  python3: $PYTHON_BIN ($PY_VER)"

# Check PyQt6
"$PYTHON_BIN" -c "import PyQt6" 2>/dev/null \
    && ok "PyQt6 is available." \
    || err "PyQt6 not found. Install with: pip install PyQt6 --break-system-packages"

# ─── systemd linger ───────────────────────────────────────────────────────────
log "Checking systemd user session linger..."
LINGER_STATUS="$(loginctl show-user "$USER" --property=Linger --value 2>/dev/null || echo 'unknown')"
if [[ "$LINGER_STATUS" == "yes" ]]; then
    ok "systemd user session linger is enabled."
else
    log "Enabling systemd linger for user ${USER} (required for user services to persist)..."
    loginctl enable-linger "$USER" 2>/dev/null \
        && ok "Linger enabled." \
        || err "Could not enable linger — may require sudo: sudo loginctl enable-linger $USER"
fi

# ─── Final Verification ───────────────────────────────────────────────────────
log "=== Final state ==="
kubectl config current-context 2>/dev/null || err "No active kubectl context"
kubectl get nodes 2>/dev/null || err "Cannot reach cluster — check minikube status"
"${BIN_DIR}/mirrord" --version 2>/dev/null || err "mirrord version check failed"

log ""
ok "AEGIS cluster bootstrap complete."
log "Launch the orchestrator: python3 aegis_orchestrator.py"
