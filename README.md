# Hosts Manager

A desktop app to view, edit and block entries in your hosts file, and to flush the DNS cache.
Linux, macOS and Windows. Written in Python with Tkinter, with no runtime dependencies.

![Main window, light theme](docs/images/main-light.png)

| Dark theme | Add entry |
|------------|-----------|
| ![Main window, dark theme](docs/images/main-dark.png) | ![Add entry dialog](docs/images/add-entry.png) |

## Features

- Add, edit and delete entries, with IPv4, IPv6 or both for one host
- Block a host on `0.0.0.0` and `::`, and unblock both in one step
- Search by part of an IP address or host name; filter by status and address type
- Warnings and an override prompt when a host or address already exists
- Suggestions from the hosts you used before
- DNS flush after every change, plus a manual button
- Light, dark, high contrast and follow-the-system appearance
- Full keyboard control and text size from 100% to 150%

## Installation

The app asks for administrator permission only when it saves or flushes. Start it as a normal user.

### Run from source

Running from source is meant for development. The code that runs as administrator then sits in a
folder your own programs can change, so install a package for everyday use.

You need [uv](https://docs.astral.sh/uv/) and a Python with Tkinter.

```bash
cd hosts-manager
uv run hosts-manager
```

If Tkinter is missing:

| System | Fix |
|--------|-----|
| Ubuntu, Debian | `sudo apt install python3-tk` |
| macOS | use the python.org installer, or `brew install python-tk` |
| Windows | re-run the python.org installer and enable "tcl/tk" |

### Install as a desktop app

Build the installer for your system (see [Building installers](#building-installers)), then:

| System | Install | Find it | Remove |
|--------|---------|---------|--------|
| Ubuntu, Debian, Mint | `sudo apt install ./hosts-manager_<version>_all.deb` | application menu | `sudo apt remove hosts-manager` |
| Windows | run `HostsManager-Setup-<version>.exe` | Start menu and Windows search | Installed apps |
| macOS | open `HostsManager-<version>-<arch>.pkg` | Spotlight and Launchpad | delete the app from Applications |

The installers are not code-signed. Windows SmartScreen and macOS Gatekeeper warn on first run. On
macOS, open Privacy & Security and choose "Open Anyway".

## Usage

| Task | How |
|------|-----|
| Add | **Add entry**, then an IPv4 address, an IPv6 address or both, and a host name |
| Block | **Block host**, then the host name |
| Edit | select a row and choose **Edit**, or double-click it |
| Delete or unblock | select rows (Ctrl or Shift for several; Cmd on macOS) and choose the button |
| Flush DNS | **Flush DNS** |
| Re-read the file | **Reload** |
| Version and contact | **About**, in the footer or in Settings |

While editing, clearing one address removes that line. Blocking a host that is blocked for one
address family adds the missing one. An identical entry is never added twice. If the host exists you
are asked to **Override** it; if the address exists you can **Replace** those lines, **Keep both**
or cancel.

### Keyboard shortcuts

On macOS use Cmd in place of Ctrl.

| Keys | Action |
|------|--------|
| Ctrl+N | Add an entry |
| Ctrl+B | Block a host |
| Ctrl+F | Search |
| Enter | Edit the selected row |
| Delete | Delete or unblock the selection |
| Ctrl+R, F5 | Reload the file |
| Ctrl+Shift+F | Flush DNS |
| Ctrl+Plus, Ctrl+Minus, Ctrl+0 | Text size |
| Ctrl+Comma | Settings |
| F1 | Shortcut list |

## How it works

| System | Hosts file | Permission prompt | DNS flush |
|--------|------------|-------------------|-----------|
| Linux | `/etc/hosts` | polkit (`pkexec`), for save and flush | `resolvectl flush-caches`, `nscd -i hosts`, `HUP` to `dnsmasq`; succeeds if any works |
| macOS | `/etc/hosts` | system password dialog, for save and flush | `dscacheutil -flushcache` and `killall -HUP mDNSResponder` |
| Windows | `%SystemRoot%\System32\drivers\etc\hosts` | UAC, for save only | `ipconfig /flushdns` |

The window runs without elevated rights. Saving starts a small helper as administrator. It writes
only the system hosts file, checks the new content against a hash, and replaces the file in one
step.

### Safety

- The previous file is copied to `hosts.hosts-manager.bak`, next to the hosts file, before each
  save. It holds one version.
- A symbolic link in place of the backup is replaced, never written through.
- Nothing is saved if the file changed since the app last read it.
- Comments and blank lines are kept. A line you edit or delete from is re-spaced.

### Your data

History is stored per user, up to 5000 records, and never leaves your computer. Delete the files to
reset the app.

| System | Folder (`history.json`, `settings.json`) |
|--------|--------|
| Linux | `~/.local/share/hosts-manager/` |
| macOS | `~/Library/Application Support/HostsManager/` |
| Windows | `%APPDATA%\HostsManager\` |

## Limitations

- Blocking covers the exact name, not its subdomains.
- The table shows the first 1000 matching rows; search to reach the others.
- Commented-out entries are not listed.
- Browsers can keep their own DNS cache; restart the browser if it still uses an old address.
- Windows security software may block changes to the hosts file.
- Screen readers cannot read Tkinter windows.
- Development and manual testing happen on Linux. Windows and macOS have had less testing; reports
  are welcome.

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

The interface tests need a display. On a headless Linux machine use `xvfb-run -a uv run pytest`.

To try changes without touching the real file:

```bash
uv run hosts-manager --hosts-file path/to/copy-of-hosts
```

That file is written with your own rights. Saving still flushes DNS, so Linux and macOS still ask
for permission.

### Project layout

```
src/hosts_manager/
    app.py            main window and user actions
    dialogs.py        add, edit, confirm and settings windows
    dropdown.py       dropdown list and select button
    autocomplete.py   text field with suggestions
    theme.py          colours and widget styles
    hosts_core.py     hosts file parsing and editing
    history.py        suggestion history
    settings.py       saved appearance and system theme detection
    system_ops.py     elevation and file access per system
    privileged.py     helper that runs as administrator
tests/                pytest suite
packaging/            installer builders and icons
docs/                 screenshots and decision records
```

`privileged.py` is passed to Python as source text when it is elevated, so it must import only the
standard library.

## Building installers

Build each installer on the system it targets. Output goes to `dist/`.

| System | Needs | Command |
|--------|-------|---------|
| Linux | `dpkg-deb` | `uv run python packaging/build_deb.py` |
| Windows | Inno Setup 6 | `uv run --group build python packaging/build_frozen.py` |
| macOS | nothing extra | `uv run --group build python packaging/build_frozen.py` |

The **Installers** GitHub Actions workflow builds all of them and attaches them to the run. Start it
by hand or push a `v*` tag. The version is set in `src/hosts_manager/__init__.py`.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Report security problems as described in
[SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © 2026 [Md Rasel Khan](mailto:mdraselkhanparla@gmail.com)
