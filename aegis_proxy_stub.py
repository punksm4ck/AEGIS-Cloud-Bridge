#!/usr/bin/env python3
"""
╔══════════════════════════════════════════════════════════════════╗
║  AEGIS PROXY STUB  ·  v3.0.0-PHALANX                           ║
║  Standalone Intercept Daemon · Launched by mirrord/systemd      ║
║  PUNKS © tsann / punksm4ck                                      ║
╚══════════════════════════════════════════════════════════════════╝

PURPOSE:
  This script is the ExecStart target for AEGIS systemd services.
  It replaces the fragile `sleep infinity` stub with a production-grade
  HTTP reverse proxy that:
    1. Binds to the local intercept port (mirrord redirects cloud traffic here)
    2. Optionally forwards requests upstream (configurable)
    3. Emits structured JSON telemetry to a Unix domain socket
    4. Signals readiness via systemd sd_notify protocol
    5. Handles graceful shutdown on SIGTERM/SIGINT

USAGE:
  aegis_proxy_stub.py --port 9999 --deployment my-service [--upstream http://localhost:8080] [--sock /tmp/aegis.sock]

ENVIRONMENT (set by systemd service):
  AEGIS_PORT         Local bind port
  AEGIS_DEPLOYMENT   Deployment name (for telemetry tagging)
  AEGIS_UPSTREAM     Optional upstream URL to forward requests
  AEGIS_SOCK         Unix domain socket path for IPC
  AEGIS_RESPONSE     Custom response body (default: AEGIS intercept page)
"""

import sys
import os
import json
import time
import signal
import socket
import logging
import argparse
import threading
import traceback
import urllib.request
import urllib.error
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

# ─── Constants ────────────────────────────────────────────────────────────────
VERSION          = "3.0.0-PHALANX"
DEFAULT_PORT     = 9999
DEFAULT_SOCK     = "/tmp/aegis_ipc.sock"
SOCK_TIMEOUT_SEC = 2
MAX_BODY_LOG     = 32 * 1024   # 32 KB cap for body logging
SHUTDOWN_TIMEOUT = 5

# ─── Logging ──────────────────────────────────────────────────────────────────
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] [STUB] %(levelname)s %(message)s",
    datefmt="%Y-%m-%dT%H:%M:%SZ",
    handlers=[logging.StreamHandler(sys.stdout)]
)
log = logging.getLogger("aegis_stub")

# ─── IPC Emitter ──────────────────────────────────────────────────────────────
class IPCEmitter:
    """
    Thread-safe JSON telemetry emitter over a Unix domain socket.
    Fails silently — the proxy NEVER crashes because the GUI isn't listening.
    """
    def __init__(self, sock_path: str):
        self.sock_path = sock_path
        self._lock = threading.Lock()

    def emit(self, payload: dict):
        """Fire-and-forget. Non-blocking. Thread-safe."""
        try:
            data = (json.dumps(payload) + "\n").encode("utf-8")
            with self._lock:
                with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
                    s.settimeout(SOCK_TIMEOUT_SEC)
                    s.connect(self.sock_path)
                    s.sendall(data)
        except (ConnectionRefusedError, FileNotFoundError, TimeoutError, OSError):
            pass   # GUI not running — silently discard
        except Exception:
            pass

# ─── Request Handler ──────────────────────────────────────────────────────────
class AegisProxyHandler(BaseHTTPRequestHandler):
    """
    Handles every HTTP method. Three modes:
      1. INSPECT  — capture + respond with AEGIS intercept page
      2. FORWARD  — capture + proxy to upstream + relay response
      3. MIRROR   — capture + respond 200 + don't affect upstream
    """
    server: "AegisProxyServer"

    # Suppress default request logging (we do our own structured logging)
    def log_message(self, fmt, *args):
        pass

    def log_error(self, fmt, *args):
        log.error(fmt % args)

    # ── Dispatch all methods ───────────────────────────────────────────────
    def do_GET(self):     self._handle()
    def do_POST(self):    self._handle()
    def do_PUT(self):     self._handle()
    def do_DELETE(self):  self._handle()
    def do_PATCH(self):   self._handle()
    def do_HEAD(self):    self._handle()
    def do_OPTIONS(self): self._handle()

    def _handle(self):
        ts = datetime.now(timezone.utc).isoformat()
        method = self.command
        path   = self.path

        # ── Read headers ──────────────────────────────────────────────────
        headers_dict = dict(self.headers)
        client_addr  = self.client_address[0]

        # ── Read body (bounded) ───────────────────────────────────────────
        body_raw  = b""
        body_text = ""
        try:
            content_length = int(self.headers.get("Content-Length", 0))
            if content_length > 0:
                to_read  = min(content_length, MAX_BODY_LOG)
                body_raw = self.rfile.read(to_read)
                try:
                    body_text = body_raw.decode("utf-8")
                except UnicodeDecodeError:
                    body_text = f"<binary {content_length} bytes>"
                if content_length > MAX_BODY_LOG:
                    body_text += f"\n... [TRUNCATED — {content_length - MAX_BODY_LOG} bytes omitted]"
        except Exception as e:
            body_text = f"<body read error: {e}>"

        # ── Mode: FORWARD ─────────────────────────────────────────────────
        upstream_status = None
        upstream_body   = None
        upstream_err    = None

        if self.server.upstream_url:
            upstream_status, upstream_body, upstream_err = self._forward(
                method, path, headers_dict, body_raw
            )

        # ── Build telemetry payload ───────────────────────────────────────
        telemetry = {
            "ts":           ts,
            "deployment":   self.server.deployment,
            "client":       client_addr,
            "method":       method,
            "path":         path,
            "headers":      headers_dict,
            "body":         body_text,
            "upstream_url": self.server.upstream_url,
            "upstream_status": upstream_status,
            "upstream_err": upstream_err,
        }

        # ── Emit to GUI over IPC ──────────────────────────────────────────
        self.server.emitter.emit(telemetry)

        # ── Log locally ───────────────────────────────────────────────────
        log.info(f"{method} {path} ← {client_addr} | upstream={upstream_status or 'none'}")

        # ── Send HTTP response ────────────────────────────────────────────
        try:
            if upstream_status and upstream_body is not None:
                # Relay upstream response
                self.send_response(upstream_status)
                self.send_header("Content-Type", "text/plain")
                self.send_header("X-AEGIS-Intercepted", "true")
                self.send_header("X-AEGIS-Deployment", self.server.deployment)
                self.end_headers()
                self.wfile.write(upstream_body)
            else:
                # Inspect/mirror mode: respond with AEGIS intercept page
                body = self._intercept_page(method, path, body_text, ts)
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("X-AEGIS-Intercepted", "true")
                self.send_header("X-AEGIS-Deployment", self.server.deployment)
                self.end_headers()
                self.wfile.write(body)
        except BrokenPipeError:
            pass   # Client closed — not our problem

    def _forward(self, method, path, headers, body):
        """Forward request to upstream. Returns (status, body_bytes, error_str|None)."""
        url = self.server.upstream_url.rstrip("/") + path
        # Strip hop-by-hop headers that must not be forwarded
        hop_by_hop = {"connection", "keep-alive", "proxy-authenticate",
                      "proxy-authorization", "te", "trailers",
                      "transfer-encoding", "upgrade", "host"}
        fwd_headers = {k: v for k, v in headers.items()
                       if k.lower() not in hop_by_hop}
        try:
            req = urllib.request.Request(url, data=body or None,
                                         headers=fwd_headers, method=method)
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, resp.read(), None
        except urllib.error.HTTPError as e:
            return e.code, e.read(), None
        except Exception as e:
            return None, None, str(e)

    def _intercept_page(self, method, path, body, ts) -> bytes:
        html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>AEGIS INTERCEPT · {self.server.deployment}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{ background: #0d1117; color: #c9d1d9; font-family: 'Courier New', monospace;
          padding: 40px; line-height: 1.6; }}
  h1 {{ color: #da3633; font-size: 1.4em; letter-spacing: 2px; margin-bottom: 24px;
        border-bottom: 1px solid #30363d; padding-bottom: 12px; }}
  .badge {{ display: inline-block; background: #238636; color: #fff; padding: 2px 10px;
             border-radius: 12px; font-size: 0.75em; margin-left: 10px; }}
  table {{ width: 100%; border-collapse: collapse; margin-top: 20px; }}
  th {{ background: #161b22; color: #8b949e; text-align: left; padding: 8px 12px;
        border: 1px solid #30363d; font-size: 0.85em; text-transform: uppercase; }}
  td {{ padding: 8px 12px; border: 1px solid #21262d; vertical-align: top; }}
  .key {{ color: #58a6ff; width: 160px; }}
  .val {{ color: #56d364; word-break: break-all; }}
  pre {{ background: #161b22; border: 1px solid #30363d; padding: 16px;
         border-radius: 6px; overflow-x: auto; color: #e6edf3;
         margin-top: 20px; font-size: 0.85em; max-height: 300px; overflow-y: auto; }}
  .ts {{ color: #8b949e; font-size: 0.8em; margin-top: 24px; }}
</style>
</head>
<body>
<h1>⬡ AEGIS CLOUD-BRIDGE <span class="badge">INTERCEPTED</span></h1>
<table>
  <tr><th class="key">Deployment</th><td class="val">{self.server.deployment}</td></tr>
  <tr><th class="key">Method</th><td class="val">{method}</td></tr>
  <tr><th class="key">Path</th><td class="val">{path}</td></tr>
  <tr><th class="key">Timestamp</th><td class="val">{ts}</td></tr>
  <tr><th class="key">Upstream</th><td class="val">{self.server.upstream_url or "None (Inspect Mode)"}</td></tr>
</table>
<pre>{body if body else "{ No request body }"}</pre>
<p class="ts">AEGIS Proxy Stub v{VERSION} · PUNKS © tsann / punksm4ck</p>
</body>
</html>""".encode("utf-8")
        return html


# ─── Threaded HTTP Server ──────────────────────────────────────────────────────
class AegisProxyServer(ThreadingMixIn, HTTPServer):
    """
    Thread-per-request HTTP server with custom attributes injected for handlers.
    ThreadingMixIn ensures one slow upstream call doesn't block all captures.
    """
    daemon_threads = True   # threads die with the process

    def __init__(self, addr, handler, deployment, upstream_url, emitter):
        super().__init__(addr, handler)
        self.deployment    = deployment
        self.upstream_url  = upstream_url
        self.emitter       = emitter
        self._shutdown_evt = threading.Event()

    def server_close(self):
        self._shutdown_evt.set()
        super().server_close()


# ─── Systemd sd_notify ────────────────────────────────────────────────────────
def sd_notify(state: str):
    """Send sd_notify message if NOTIFY_SOCKET is set (systemd Type=notify support)."""
    sock_path = os.environ.get("NOTIFY_SOCKET")
    if not sock_path:
        return
    try:
        msg = state.encode("utf-8")
        if sock_path.startswith("@"):
            sock_path = "\0" + sock_path[1:]  # abstract namespace
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as s:
            s.sendto(msg, sock_path)
    except Exception:
        pass


# ─── Graceful Shutdown ────────────────────────────────────────────────────────
_server_ref = None

def _handle_signal(signum, frame):
    log.info(f"Signal {signum} received — initiating graceful shutdown...")
    sd_notify("STOPPING=1")
    if _server_ref:
        threading.Thread(target=_server_ref.shutdown, daemon=True).start()


# ─── Main ─────────────────────────────────────────────────────────────────────
def main():
    global _server_ref

    parser = argparse.ArgumentParser(
        description=f"AEGIS Proxy Stub v{VERSION} — mirrord/systemd intercept daemon"
    )
    parser.add_argument("--port",       type=int, default=int(os.environ.get("AEGIS_PORT", DEFAULT_PORT)))
    parser.add_argument("--deployment", type=str, default=os.environ.get("AEGIS_DEPLOYMENT", "unknown"))
    parser.add_argument("--upstream",   type=str, default=os.environ.get("AEGIS_UPSTREAM", ""))
    parser.add_argument("--sock",       type=str, default=os.environ.get("AEGIS_SOCK", DEFAULT_SOCK))
    args = parser.parse_args()

    upstream = args.upstream.strip() or None

    log.info(f"AEGIS Proxy Stub v{VERSION} starting")
    log.info(f"  Deployment : {args.deployment}")
    log.info(f"  Bind port  : {args.port}")
    log.info(f"  Upstream   : {upstream or 'None (Inspect Mode)'}")
    log.info(f"  IPC socket : {args.sock}")

    emitter = IPCEmitter(args.sock)

    try:
        server = AegisProxyServer(
            ("0.0.0.0", args.port),
            AegisProxyHandler,
            deployment   = args.deployment,
            upstream_url = upstream,
            emitter      = emitter
        )
    except OSError as e:
        log.critical(f"Cannot bind to port {args.port}: {e}")
        sys.exit(1)

    _server_ref = server

    # Register signals for graceful shutdown
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT,  _handle_signal)

    # Emit WATCHDOG keepalive in background
    watchdog_usec = int(os.environ.get("WATCHDOG_USEC", 0))
    if watchdog_usec > 0:
        interval = (watchdog_usec / 1_000_000) / 2
        def _watchdog():
            while not server._shutdown_evt.is_set():
                sd_notify("WATCHDOG=1")
                time.sleep(interval)
        threading.Thread(target=_watchdog, daemon=True).start()

    # Signal readiness to systemd
    sd_notify(f"READY=1\nSTATUS=AEGIS Proxy Stub listening on port {args.port}")

    log.info(f"Listening on 0.0.0.0:{args.port} — AEGIS shield is ACTIVE")

    # Emit startup telemetry to GUI
    emitter.emit({
        "ts":         datetime.now(timezone.utc).isoformat(),
        "event":      "stub_started",
        "deployment": args.deployment,
        "port":       args.port,
        "upstream":   upstream,
        "version":    VERSION,
    })

    try:
        server.serve_forever()
    except Exception as e:
        log.error(f"Server error: {e}\n{traceback.format_exc()}")
    finally:
        log.info("AEGIS Proxy Stub shutdown complete.")
        emitter.emit({
            "ts":         datetime.now(timezone.utc).isoformat(),
            "event":      "stub_stopped",
            "deployment": args.deployment,
        })
        server.server_close()


if __name__ == "__main__":
    main()
