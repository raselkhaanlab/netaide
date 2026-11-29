# ADR-0001: uv, src layout and pytest

**Status:** Accepted
**Date:** 2026-11-29
**Deciders:** Md Rasel Khan

## Context

The project is about to be published as open source. Modules sat in the repository root, there was
no project metadata or lock file, and build requirements lived in `requirements.txt`. The app has no
runtime dependencies and ships as a `.deb` and as PyInstaller bundles.

## Decision

Manage the project with uv, keep the package in `src/hosts_manager/`, run the tests in `tests/` with
pytest, and lint with ruff. Build with hatchling and read the version from the package.

## Options considered

| Option | Complexity | For | Against |
|--------|------------|-----|---------|
| uv, `src/` layout | low | one tool for Python, lock file and commands; tests import the installed package | contributors must install uv |
| pip and venv, flat layout | low | nothing new to install | no lock file; imports can work only from the repository root |
| Poetry | medium | established | slower, and manages less of the toolchain than uv |

Build backend: `uv_build` needs the version written in `pyproject.toml`, and reading it at run time
then depends on package metadata, which the `.deb` does not carry. Hatchling reads the version from
`__init__.py`, which every distribution form includes.

Subpackages such as `ui/` and `core/`: not worth the extra import depth at ten modules.

## Consequences

- Imports inside the package are relative; packaged builds start from `packaging/entry.py`.
- `privileged.py` must stay free of package imports, because it is executed from source text.
- Supported Python is 3.10 and later.
- Revisit subpackages if the package grows much beyond its present size.
