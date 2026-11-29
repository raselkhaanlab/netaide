<img src="packaging/icons/hosts-manager-128.png" alt="Hosts Manager logo" width="96">

# Hosts Manager

A desktop toolkit that helps developers manage and troubleshoot local networking, from host
mappings and DNS to connections and ports. For Linux, macOS and Windows. Written in Python with
Tkinter; [psutil](https://github.com/giampaolo/psutil) is its only library beyond the standard one.

![Main window, light theme](docs/images/main-light.png)

| Check a domain and test the connection | Test a server by IP address |
|----------|-------|
| ![Domain tools, by domain](docs/images/domain.png) | ![Domain tools, by IP address](docs/images/ip.png) |

| Profiles | Profile editor |
|----------|-------|
| ![Profiles tab](docs/images/profiles.png) | ![Profile editor](docs/images/profile-editor.png) |

![Ports tab](docs/images/ports.png)

| Dark theme | Add entry |
|------------|-----------|
| ![Main window, dark theme](docs/images/main-dark.png) | ![Add entry dialog](docs/images/add-entry.png) |

| Settings | About |
|----------|-------|
| ![Settings window](docs/images/settings.png) | ![About window](docs/images/about.png) |

## Features

- **Hosts file:** add, edit, block, search and filter entries, with backups and DNS flush
- **Domain tools:** see where a name points and who answered; test port, TLS, certificate and HTTP
- **Profiles:** keep sets such as dev, staging and prod and switch one into the hosts file
- **Ports:** find which program holds a port and stop it
- Light, dark and high contrast appearance, adjustable text size and full keyboard control

## Documentation

- [Feature list](docs/FEATURES.md)
- [User guide](docs/USER_GUIDE.md)
- [Changelog](CHANGELOG.md)

## Installation

Download the file for your system from the
[Releases page](https://github.com/raselkhaanlab/netaide/releases/latest). The installers
need no separate Python on Windows or macOS.

| System | File |
|--------|------|
| Ubuntu 22.04 or later, Debian 12 or later, Linux Mint 21 or later | `hosts-manager_<version>_all.deb` |
| Windows, 64-bit | `HostsManager-Setup-<version>.exe` |
| Mac with Apple silicon | `HostsManager-<version>-arm64.pkg` |
| Mac with an Intel processor | `HostsManager-<version>-x86_64.pkg` |

The app asks for administrator permission only when it saves, flushes, or when you ask for it on
the Ports tab. Start it as a normal user.
The installers are not code-signed, so Windows and macOS warn before the first install.

### Linux

1. Open a terminal in the folder with the downloaded file.
2. Install it. Keep the `./`, otherwise `apt` searches online for that name.

   ```bash
   sudo apt install ./hosts-manager_<version>_all.deb
   ```

3. Open the application menu and search for **Hosts Manager**, or run `hosts-manager`.

To update, install the newer file the same way. Other distributions can
[run from source](#run-from-source).

### Windows

1. Double-click `HostsManager-Setup-<version>.exe`.
2. If **Windows protected your PC** appears, choose **More info**, then **Run anyway**.
3. Allow the administrator prompt and follow the steps. A desktop shortcut is optional.
4. Press the Windows key and type **Hosts Manager**.

To update, run the newer installer.

### macOS

1. Double-click the `.pkg` file for your processor. **Apple menu > About This Mac** shows which one
   you have.
2. If macOS blocks it, open **System Settings > Privacy & Security** and choose **Open Anyway**.
3. Follow the installer and enter your password.
4. Open **Hosts Manager** from Spotlight, Launchpad or the Applications folder.

To update, install the newer package.

## Uninstall

Uninstalling does not change your hosts file: entries and blocked hosts stay as they are. To undo
them, delete or unblock them in the app first.

### Linux

Right-click the **Hosts Manager** icon in the application menu or dock, choose
**Uninstall Hosts Manager** and enter your password. Or use a terminal:

```bash
sudo apt remove hosts-manager
```

Optional, to remove your history, settings and the last backup:

```bash
rm -rf ~/.local/share/hosts-manager
sudo rm -f /etc/hosts.hosts-manager.bak
```

### Windows

1. Open **Settings > Apps > Installed apps**.
2. Find **Hosts Manager**, open its menu and choose **Uninstall**.

Optional: delete the folder `%APPDATA%\HostsManager` (history and settings) and the file
`C:\Windows\System32\drivers\etc\hosts.hosts-manager.bak` (needs administrator rights).

### macOS

```bash
sudo rm -rf "/Applications/Hosts Manager.app"
sudo pkgutil --forget com.mdraselkhan.hostsmanager
```

Optional, to remove your history, settings and the last backup:

```bash
rm -rf ~/Library/Application\ Support/HostsManager
sudo rm -f /etc/hosts.hosts-manager.bak
```

## Run from source

Running from source is meant for development. The code that runs as administrator then sits in a
folder your own programs can change, so install a package for everyday use.

You need [uv](https://docs.astral.sh/uv/) and a Python with Tkinter.

```bash
git clone https://github.com/raselkhaanlab/netaide.git
cd netaide
uv run hosts-manager
```

If Tkinter is missing:

| System | Fix |
|--------|-----|
| Ubuntu, Debian | `sudo apt install python3-tk` |
| macOS | use the python.org installer, or `brew install python-tk` |
| Windows | re-run the python.org installer and enable "tcl/tk" |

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
    about.py          name, version and developer details
    resolver.py       domain lookup through the system resolver
    dnsinfo.py        which DNS server the system uses
    probe.py          port, TLS, certificate and HTTP checks
    scrolling.py      scrolling page area
    dialogs.py        add, edit, confirm and settings windows
    panels.py         the Domain tools page
    profile_panel.py  the Profiles page and editor
    profiles.py       saved profiles and the block in the hosts file
    ports_panel.py    the Ports page
    ports.py          listening ports and stopping processes; also runs as administrator
    ports_admin.py    asks that administrator helper
    dropdown.py       dropdown list and select button
    autocomplete.py   text field with suggestions
    theme.py          colours and widget styles
    hosts_core.py     hosts file parsing and editing
    history.py        suggestion history
    settings.py       saved appearance and system theme detection
    system_ops.py     elevation and file access per system
    privileged.py     helper that runs as administrator
tests/                pytest suite
packaging/            installer builders, logo drawing and icons
docs/                 feature list, user guide, screenshots and decisions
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
