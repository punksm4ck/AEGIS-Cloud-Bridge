#!/usr/bin/env bash
# ╔══════════════════════════════════════════════════════════════════╗
# ║  AEGIS DAEMONIZER  ·  v3.0.0-PHALANX                          ║
# ║  Standalone systemd service installer for AEGIS intercepts      ║
# ║  PUNKS © tsann / punksm4ck                                     ║
# ╚══════════════════════════════════════════════════════════════════╝
#
# USAGE:
#   aegis_daemonizer.sh <deployment> <local_port> [remote_port] [upstream_url]
#
# EXAMPLES:
#   aegis_daemonizer.sh my-api 9999
#   aegis_daemonizer.sh my-api 9999 8080 http://localhost:3000
#
# REQUIREMENTS:
#   - mirrord in ~/.local/bin/mirrord
#   - aegis_proxy_stub.py adjacent to this script
#   - systemd user session active (loginctl enable-linger $USER)

set -euo pipefail

# ─── Helpers ──────────────────────────────────────────────────────────────────
log()    { printf '[%s] [AEGIS] %s\n' "$(date -u +%T)" "$*"; }
err()    { printf '[%s] [ERROR] %s\n' "$(date -u +%T)" "$*" >&2; }
die()    { err "$*"; exit 1; }

# ─── Argument Validation ──────────────────────────────────────────────────────
[[ $# -lt 2 ]] && die "Usage: $0 <deployment> <local_port> [remote_port] [upstream_url]"

DEPLOYMENT_NAME="$1"
LOCAL_PORT="$2"
REMOTE_PORT="${3:-80}"
UPSTREAM_URL="${4:-}"

# Validate deployment name: alphanumeric + hyphens only
[[ "$DEPLOYMENT_NAME" =~ ^[a-zA-Z0-9][a-zA-Z0-9\-]{0,62}$ ]] \
    || die "Invalid deployment name: '$DEPLOYMENT_NAME' (alphanumeric + hyphens only)"

# Validate ports are integers in safe range
validate_port() {
    local port="$1" label="$2"
    [[ "$port" =~ ^[0-9]+$ ]] || die "Invalid $label port: '$port'"
    (( port >= 1024 && port <= 65535 )) || die "$label port $port out of range (1024–65535)"
}
validate_port "$LOCAL_PORT"  "local"
validate_port "$REMOTE_PORT" "remote"

# Validate upstream URL if provided
if [[ -n "$UPSTREAM_URL" ]]; then
    [[ "$UPSTREAM_URL" =~ ^https?:// ]] \
        || die "Invalid upstream URL: must begin with http:// or https://"
fi

# ─── Paths ────────────────────────────────────────────────────────────────────
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
STUB_SCRIPT="${SCRIPT_DIR}/aegis_proxy_stub.py"
MIRRORD_BIN="${HOME}/.local/bin/mirrord"
PYTHON_BIN="$(command -v python3 || true)"
KUBECONFIG="${KUBECONFIG:-${HOME}/.kube/config}"
IPC_SOCK="/tmp/aegis_ipc.sock"

CONFIG_DIR="${HOME}/.config/mirrord"
SERVICE_DIR="${HOME}/.config/systemd/user"
CONFIG_FILE="${CONFIG_DIR}/aegis-${DEPLOYMENT_NAME}.json"
SERVICE_FILE="${SERVICE_DIR}/aegis-${DEPLOYMENT_NAME}.service"
SERVICE_NAME="aegis-${DEPLOYMENT_NAME}.service"

# ─── Preflight Checks ─────────────────────────────────────────────────────────
log "Preflight checks..."

[[ -f "$STUB_SCRIPT" ]]  || die "aegis_proxy_stub.py not found at: $STUB_SCRIPT"
[[ -x "$MIRRORD_BIN" ]]  || die "mirrord not found or not executable at: $MIRRORD_BIN"
[[ -n "$PYTHON_BIN" ]]   || die "python3 not found in PATH"
[[ -f "$KUBECONFIG" ]]   || log "WARNING: kubeconfig not found at $KUBECONFIG — cluster access may fail"

log "  Deployment  : ${DEPLOYMENT_NAME}"
log "  Local port  : ${LOCAL_PORT}"
log "  Remote port : ${REMOTE_PORT}"
log "  Upstream    : ${UPSTREAM_URL:-none (Inspect Mode)}"
log "  Stub        : ${STUB_SCRIPT}"
log "  IPC socket  : ${IPC_SOCK}"

# ─── Write mirrord Config (atomic) ────────────────────────────────────────────
mkdir -p "$CONFIG_DIR"
TMP_CONFIG="$(mktemp "${CONFIG_DIR}/.aegis_tmp_XXXXXX")"
cat > "$TMP_CONFIG" <<EOCONFIG
{
  "target": "deployment/${DEPLOYMENT_NAME}",
  "feature": {
    "network": {
      "incoming": {
        "mode": "steal",
        "port_mapping": [[${LOCAL_PORT}, ${REMOTE_PORT}]]
      }
    }
  }
}
EOCONFIG
mv "$TMP_CONFIG" "$CONFIG_FILE"
log "mirrord config written: ${CONFIG_FILE}"

# ─── Build ExecStart ──────────────────────────────────────────────────────────
EXEC_STUB="${MIRRORD_BIN} exec -f ${CONFIG_FILE} -- \
${PYTHON_BIN} ${STUB_SCRIPT} \
--port ${LOCAL_PORT} \
--deployment ${DEPLOYMENT_NAME} \
--sock ${IPC_SOCK}"

[[ -n "$UPSTREAM_URL" ]] && EXEC_STUB="${EXEC_STUB} --upstream ${UPSTREAM_URL}"

# ─── Write systemd Unit (atomic) ──────────────────────────────────────────────
mkdir -p "$SERVICE_DIR"
TMP_SERVICE="$(mktemp "${SERVICE_DIR}/.aegis_tmp_XXXXXX")"
cat > "$TMP_SERVICE" <<EOSERVICE
[Unit]
Description=AEGIS Cloud-Bridge Intercept: ${DEPLOYMENT_NAME}
After=network.target

[Service]
Type=notify
Environment="KUBECONFIG=${KUBECONFIG}"
Environment="PATH=${HOME}/.local/bin:/usr/local/bin:/usr/bin:/bin"
Environment="AEGIS_PORT=${LOCAL_PORT}"
Environment="AEGIS_DEPLOYMENT=${DEPLOYMENT_NAME}"
Environment="AEGIS_SOCK=${IPC_SOCK}"
$([ -n "$UPSTREAM_URL" ] && echo "Environment=\"AEGIS_UPSTREAM=${UPSTREAM_URL}\"")
ExecStart=${EXEC_STUB}
Restart=on-failure
RestartSec=3
WatchdogSec=30
TimeoutStartSec=30
TimeoutStopSec=10

[Install]
WantedBy=default.target
EOSERVICE
mv "$TMP_SERVICE" "$SERVICE_FILE"
log "systemd unit written: ${SERVICE_FILE}"

# ─── Enable and Start ─────────────────────────────────────────────────────────
log "Reloading systemd user daemon..."
systemctl --user daemon-reload

log "Enabling and starting ${SERVICE_NAME}..."
systemctl --user enable  "$SERVICE_NAME"
systemctl --user restart "$SERVICE_NAME"

# ─── Wait for readiness (Type=notify) ─────────────────────────────────────────
log "Waiting for service to signal readiness (max 15s)..."
READY=0
for i in $(seq 1 15); do
    sleep 1
    STATUS="$(systemctl --user is-active "$SERVICE_NAME" 2>/dev/null || true)"
    if [[ "$STATUS" == "active" ]]; then
        READY=1
        break
    fi
    printf '.'
done
printf '\n'

if [[ "$READY" -eq 1 ]]; then
    log "SUCCESS: AEGIS shield is ACTIVE for ${DEPLOYMENT_NAME}"
    log "Intercepting remote port ${REMOTE_PORT} → local port ${LOCAL_PORT}"
else
    err "Service did not reach active state within 15s. Check logs:"
    systemctl --user status "$SERVICE_NAME" --no-pager || true
    exit 1
fi

# ─── Tail initial log ─────────────────────────────────────────────────────────
log "--- Service status ---"
systemctl --user status "$SERVICE_NAME" --no-pager || true
