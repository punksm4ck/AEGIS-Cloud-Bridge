# Security Policy

## Supported Versions

| Version | Supported |
|---|---|
| 3.0.0-PHALANX | ✅ Active |
| 2.0.0 | ❌ End of life |
| 1.0.0 | ❌ End of life |

Only the latest release receives security fixes.

## Reporting a Vulnerability

**Do not open a public GitHub issue for security vulnerabilities.**

Report security issues directly to the maintainer:

- **GitHub:** [@punksm4ck](https://github.com/punksm4ck)
- **Subject line:** `[AEGIS SECURITY] <brief description>`

Include:
- Description of the vulnerability and potential impact
- Steps to reproduce
- Affected version(s)
- Any suggested mitigations if known

You can expect an acknowledgement within 48 hours and a resolution timeline
within 7 days for critical issues.

## Security Design Notes

AEGIS Cloud-Bridge is a local desktop tool. Its threat model assumes:

- The GUI and proxy stub run on a trusted local machine
- The Kubernetes cluster is accessed via an existing authenticated kubeconfig
- The IPC Unix socket (`/tmp/aegis_ipc.sock`) is local-only and not exposed to the network

Key hardening measures in v3.0.0-PHALANX:
- No `shell=True` in any subprocess call — full shell injection surface eliminated
- Deployment name, port, and upstream URL validated before any filesystem or process operation
- All config and service file writes are atomic (`mkstemp → os.replace`)
- Proxy stub reads request bodies with a 32KB cap to prevent memory exhaustion
- No credentials, tokens, or kubeconfig content are logged or emitted over IPC
