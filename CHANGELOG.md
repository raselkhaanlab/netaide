# Changelog

## Unreleased

### Added

- Routes tab: reach programs on this computer by a name over HTTPS, such as `https://app.test`,
  through a private proxy that NetAide runs; names end in `.test` or `.localhost`
- One-step setup of a private certificate that the system and Chrome and Firefox (Linux) trust and
  that is valid only for `.test` and `.localhost`, and **Remove proxy setup** to undo it
- The Linux package carries the proxy program (Caddy 2.11.9) and is built per processor
  (`amd64`, `arm64`); the Windows and macOS installers carry it too
- Ports tab: see which program holds each TCP port and stop your own processes
- Ports tab: read every owner and stop other users' processes with administrator rights; show the
  command for Docker containers and system services
- Hosts profiles: save sets of entries and switch one in or out of the hosts file
- Check domain: see the addresses this computer resolves a name to, the DNS server and host
  name behind them, and an adjustable timeout
- Connection test: port, TLS, certificate, HTTP status and time per step
- Test a domain against an IP address of your choice before adding it to the hosts file
- Test a server by IP address alone, with its reverse DNS name and certificate names
- Port list with everyday services first, searchable by number or service name
- Ctrl+A (Cmd+A on macOS) selects all text in every field
- About window with the version, developer contacts and license
- Linux: uninstall from the menu or dock icon
- Feature list and user guide in `docs/`

### Changed

- The password prompt on Linux and macOS says that NetAide is asking, and what for
- New layout with Hosts, Domain tools, Profiles and Ports tabs; Flush DNS is in the bottom bar
- New colours: emerald in light mode, yellow in dark and high contrast modes, with the focus
  ring matching each
- New logo and a smaller footer credit
- `psutil` is now required
- macOS ships as a `.pkg` installer
- Hosts Manager is now **NetAide**, with a new logo. History, settings and profiles are copied
  from the old folder on first start, an old profile block in the hosts file keeps working, and the
  Linux package replaces `hosts-manager`

### Fixed

- Large hosts files stay responsive; the table shows the first 1000 matching rows
- The administrator helper writes only the system hosts file, never follows a symlink at the
  backup path, and replaces the file in one step
- Changing theme or text size no longer flashes the window or moves the settings window, and
  theme changes are much faster

## 1.0.0 (2026-11-29)

First public version.

- View, search, filter, add, edit and delete hosts entries for IPv4 and IPv6
- Block and unblock hosts
- Suggestions from history
- Automatic and manual DNS flush on Linux, macOS and Windows
- Light, dark, high contrast and system appearance, with adjustable text size
- Debian package; build scripts for Windows and macOS installers
