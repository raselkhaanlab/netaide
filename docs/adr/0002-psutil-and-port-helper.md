# ADR-0002: psutil and a second administrator helper

**Status:** Accepted
**Date:** 2026-11-30
**Deciders:** Md Rasel Khan

## Context

The Ports tab needs to list listening ports with their processes, and to stop them, on Linux, macOS
and Windows. ADR-0001 describes an app without runtime dependencies. Some owners are visible, and
some processes can be stopped, only with administrator rights.

## Decision

Depend on `psutil` 5.9 or later. Keep the administrator work for ports in `ports.py`, run from its
source text as a helper separate from `privileged.py`, which still writes only the hosts file.

## Options considered

| Option | For | Against |
|--------|-----|---------|
| `psutil` | one interface on all systems; guards against reused process numbers | first dependency |
| `ss`, `lsof`, `netstat` output | no dependency | three parsers; localised output |

## Consequences

- The Linux package depends on `python3-psutil`; frozen builds bundle it with its license.
- The helper trusts nothing about a process from its caller and looks it up again.
- `ports.py` may import only the standard library and `psutil`.
