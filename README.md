<img src="packaging/icons/hosts-manager-128.png" alt="Hosts Manager logo" width="96">

# Hosts Manager

A desktop app to manage your hosts file: edit and block entries, switch profiles such as dev and
prod, check where a domain points, test connections to servers, find which program holds a port
and stop it, and flush the DNS cache. Linux, macOS and Windows. Written in Python with Tkinter;
[psutil](https://github.com/giampaolo/psutil) is its only library beyond the standard one.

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

- Add, edit and delete entries, with IPv4, IPv6 or both for one host
- Block a host on `0.0.0.0` and `::`, and unblock both in one step
- Search by part of an IP address or host name; filter by status and address type
- Warnings and an override prompt when a host or address already exists
- Check which IP address this computer resolves a domain to, and whether the hosts file, a block
  or which DNS server answered, with a timeout you choose
- Test a connection: open port, TLS version, certificate expiry and issuer, HTTP status and
  redirect, with the time each step took
- Profiles: keep sets such as dev, staging and prod and switch one into the hosts file
- Ports: see which program listens on each TCP port, with its command and folder, and stop your
  own processes when a port is "already in use"
- Suggestions from the hosts you used before
- DNS flush after every change, plus a manual button
- Light, dark, high contrast and follow-the-system appearance
- Full keyboard control and text size from 100% to 150%

## Installation

Download the file for your system from the
[Releases page](https://github.com/raselkhaanlab/hosts-manager/releases/latest). The installers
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
git clone https://github.com/raselkhaanlab/hosts-manager.git
cd hosts-manager
uv run hosts-manager
```

If Tkinter is missing:

| System | Fix |
|--------|-----|
| Ubuntu, Debian | `sudo apt install python3-tk` |
| macOS | use the python.org installer, or `brew install python-tk` |
| Windows | re-run the python.org installer and enable "tcl/tk" |

## Usage

| Task | How |
|------|-----|
| Add | **Add entry**, then an IPv4 address, an IPv6 address or both, and a host name |
| Block | **Block host**, then the host name |
| Edit | select a row and choose **Edit**, or double-click it |
| Delete or unblock | select rows (Ctrl or Shift for several; Cmd on macOS) and choose the button |
| Flush DNS | **Flush DNS** |
| Re-read the file | **Reload** |
| Switch a set of hosts | **Profiles** tab, **New profile**, then select it; select **None** to switch off |
| See where a domain points | **Domain tools** tab, type a name or paste a URL, then **Resolve** |
| Test the server | after resolving, pick a port and choose **Test connection** |
| Test a server by IP alone | **Domain tools**, **By IP address**, then **Test connection** |
| Try an address before mapping it | type the domain and the IP, **Test connection**, then **Add to hosts** |
| Free a busy port | **Ports** tab, type the port number, select the row, **Stop process** |
| See who holds an unknown port | **Ports** tab, **Show all (admin)** |
| Version and contact | **About**, at the top or in Settings |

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
| Ctrl+A | Select all text in a field |
| Ctrl+L | Check a domain |
| Ctrl+1 to Ctrl+4 | Hosts, Domain tools, Profiles and Ports tabs |
| Enter | Edit the selected row |
| Delete | Delete or unblock the selection |
| Ctrl+R, F5 | Reload the file or the port list |
| Ctrl+Shift+F | Flush DNS |
| Ctrl+Plus, Ctrl+Minus, Ctrl+0 | Text size |
| Ctrl+Comma | Settings |
| F1 | Shortcut list |

## How it works

**By IP address** tests a server without a domain name. It shows the reverse DNS name, checks the
certificate chain and expiry, and lists the names the certificate was issued for instead of matching
one.

**Test connection** connects to the address in the IP field and presents the domain name to it.
Resolving fills in the first address and the field lists all of them. The port list can be searched
by number or service name. With your own address nothing
in the hosts file changes, so you can check a server before mapping the name to it; **Add to hosts**
then opens the add form filled in. Ports 443 and 8443 check TCP, TLS, the certificate and HTTP; 80
and 8080 check TCP and HTTP; other ports check TCP only. It sends one `HEAD /` request, does not
follow redirects, and sends nothing over a connection whose certificate is not trusted. Blocked
names are never contacted. Everything uses the Python standard library, and proxies are not used.

**Check domain**, on the Domain tools tab, asks the operating system's own resolver, the same call other programs use, so the
hosts file and the system DNS cache apply. No external tool or web service is involved; looking up
a name that is not in the hosts file sends a normal DNS query. A browser can get a different answer
if it uses Secure DNS, its own cache or a proxy.

For answers from DNS it also shows the server in use, its host name and the network, read with the
system's own tools: `resolvectl` on Linux, `scutil` on macOS and PowerShell on Windows. No system
confirms which server produced a particular answer, so this is the server set up for that network.
Linux also says whether the answer came from the cache. A lookup stops waiting after the timeout,
5 seconds unless you choose another.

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

| System | Folder (`history.json`, `settings.json`, `lookups.json`, `profiles.json`) |
|--------|--------|
| Linux | `~/.local/share/hosts-manager/` |
| macOS | `~/Library/Application Support/HostsManager/` |
| Windows | `%APPDATA%\HostsManager\` |

## Profiles

A profile is a saved list of `IP name [name...]` lines. One can be active at a time. Switching it on
adds a marked block to the hosts file:

```
# >>> Hosts Manager profile: dev
10.0.0.5    api.shop.test
# <<< Hosts Manager profile
```

A line of yours that names one of the same hosts is commented out with `# [Hosts Manager off]`,
because the system would use it first; other names on that line keep working from inside the block.
Switching to another profile or to **None** restores those lines exactly. `localhost` cannot be put
in a profile. The active profile is read from the hosts file itself; changes made to the block by
hand are reported, and damaged markers stop any switching until you fix them. Switch profiles off
before uninstalling if you do not want the block to stay.

## Ports

The list shows TCP ports that programs are listening on. Processes you started can be stopped
right away. **Show all (admin)** asks for your password once and reads the owner, command and folder
of every listener, as they were at that moment; **Stop (admin)** asks again before it stops another
user's process.

The app first asks the process to end and offers **Force stop** if it does not; on Windows it ends
at once. It checks that the process number still belongs to the same program, and it never stops
parts of the operating system or itself.

Without administrator rights the details of other users' and system processes are hidden. Linux
lists those ports as **Unknown**, macOS leaves them out (search the number to see whether it is
taken), and Windows may show them without details.

Docker ports, containers and Linux system services are not ended as processes. The app shows the
command to use instead, such as `docker stop` or `sudo systemctl stop`, with a button to copy it.
A service manager may start a program again; the app tells you when the port is taken once more.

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
