# ADR-0003: cryptography for the proxy's certificate authority

**Status:** Accepted
**Date:** 2026-12-02
**Deciders:** Md Rasel Khan

## Context

The Routes tab serves local sites over HTTPS from a private Caddy. Its certificates come from a
certificate authority that NetAide makes and the user trusts once. That authority must be limited
to the names `.test` and `.localhost`, so that a stolen copy of its key cannot sign a certificate
for any real site. The limit is a critical name constraint inside the root certificate, which
Caddy's own authority cannot add. The root has to be made on Linux, macOS and Windows.

## Decision

Depend on `cryptography` 41 or later and make the root in `proxy_ca.py`: an ECDSA P-256 key, a
ten-year certificate allowed to sign only certificates, with a critical name constraint permitting
only `test` and `localhost`.

## Options considered

| Option | For | Against |
|--------|-----|---------|
| `cryptography` | same code on all systems; no program to find or run | second dependency; wheels are larger |
| the `openssl` command | no dependency | absent on Windows; the one on macOS may lack `-addext`; output differs |
| Caddy's own authority | nothing to write | cannot be limited to two names |

## Consequences

- NetAide starts and works without `cryptography`; only the Routes page needs it, and says what to
  install when it is missing (`routes_support.py`). The Linux package therefore recommends
  `python3-cryptography` rather than requiring it, because Debian 12 and Ubuntu 22.04 ship versions
  older than 41 and would otherwise not be able to install NetAide at all.
- Frozen builds bundle `cryptography` with its license.
- The root and its key live in the user's own data folder, the key readable only by that user.
- A root that is damaged, expired or not limited as above is refused and never replaced silently,
  because the operating system and browsers would still trust the old one.
- `proxy_ca.py` is not run as administrator and may import `cryptography`; `privileged.py` and
  `ports.py` still may not.
- `trust.py`, the administrator helper that trusts or untrusts the root, is the one exception: it
  imports `cryptography` so it can check for itself that a certificate is the NetAide root limited
  to `.test` and `.localhost` before installing it, instead of trusting what it is told.
