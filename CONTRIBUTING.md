# Contributing

Bug reports and pull requests are welcome.

## Reporting a bug

Include your operating system and version, the app version (`netaide --version`), the steps,
what you expected and what happened. Remove private host names and addresses first.

## Making a change

1. Fork the repository and create a branch.
2. Run `uv sync`.
3. Write a test that fails, then make it pass.
4. Run `uv run pytest` and `uv run ruff check .`.
5. Open a pull request that says what changed, why, and which systems you tried it on.

## Guidelines

- The only runtime dependencies beyond the Python standard library are `psutil`, used for the
  Ports tab, and `cryptography`, used to make the certificate authority of the local proxy. Keep it
  that way, and stay compatible with psutil 5.9 and cryptography 41 for older Linux releases.
  Only `routes_support.py` may decide whether `cryptography` is there; every other module that
  imports it is loaded lazily from it, so the rest of the program starts without it.
- `privileged.py` runs as administrator. Keep it small and standard-library only.
- `ports.py` also runs as administrator, from its source text: it may import only the standard
  library and `psutil`, and it must check every request itself.
- New colours go into every palette in `theme.py`; the contrast tests must pass.
- Every action must work from the keyboard.
- Comment only what the code cannot say.
- The logo is drawn by `packaging/render_icons.py`; commit the images it writes.
- Use example addresses and `.test` host names in tests and screenshots.

## Updating Caddy

The proxy program is pinned in `packaging/caddy.lock`: one release archive per system and processor,
each with its SHA-512. Builds fail unless the archive matches and the program inside is for the
right system and processor.

1. Download `caddy_<version>_checksums.txt` and its `.sig` and `.pem` from the release page.
2. Check the signature with `cosign verify-blob`. The certificate identity must be
   `https://github.com/caddyserver/caddy/.github/workflows/release.yml@refs/tags/v<version>` and
   the issuer `https://token.actions.githubusercontent.com`.
3. Copy the SHA-512 of each of the six archives from the checked file into the lock, and set the
   file names and the version.
4. Run `uv run --locked pytest`, then build the Linux package and try it before a release.

Each package ships Caddy's licence (`caddy-LICENSE.txt`), taken from the archive.
