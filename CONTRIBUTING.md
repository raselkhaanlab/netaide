# Contributing

Bug reports and pull requests are welcome.

## Reporting a bug

Include your operating system and version, the app version (`hosts-manager --version`), the steps,
what you expected and what happened. Remove private host names and addresses first.

## Making a change

1. Fork the repository and create a branch.
2. Run `uv sync`.
3. Write a test that fails, then make it pass.
4. Run `uv run pytest` and `uv run ruff check .`.
5. Open a pull request that says what changed, why, and which systems you tried it on.

## Guidelines

- The only runtime dependency beyond the Python standard library is `psutil`, used for the Ports
  tab. Keep it that way, and stay compatible with version 5.9 for older Linux releases.
- `privileged.py` runs as administrator. Keep it small and standard-library only.
- `ports.py` also runs as administrator, from its source text: it may import only the standard
  library and `psutil`, and it must check every request itself.
- New colours go into every palette in `theme.py`; the contrast tests must pass.
- Every action must work from the keyboard.
- Comment only what the code cannot say.
- The logo is drawn by `packaging/render_icons.py`; commit the images it writes.
- Use example addresses and `.test` host names in tests and screenshots.
