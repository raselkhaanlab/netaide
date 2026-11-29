# Changelog

## Unreleased

- Ports tab: see which program holds each TCP port and stop your own processes
- Ports tab: read every owner and stop other users' processes with administrator rights; show the
  command for Docker containers and system services
- New dependency: `psutil`
- Hosts profiles: save sets of entries and switch one in or out of the hosts file
- Test a server by IP address alone, with its reverse DNS name and certificate names
- Search the port list by service name; wider port field and list
- Ctrl+A (Cmd+A on macOS) selects all text in every field
- Longer port list for the connection test, with everyday services first
- Test a domain against an IP address of your choice before adding it to the hosts file
- Connection test: port, TLS, certificate, HTTP status and time per step
- New layout with Hosts and Domain tools tabs; Flush DNS moves to the bottom bar
- Check domain: see the addresses this computer resolves a name to, the DNS server and host
  name behind them, and an adjustable timeout
- Linux: uninstall from the menu or dock icon
- New logo
- About window with the version, developer contacts and license; smaller footer credit
- New colours: emerald in light mode, yellow in dark and high contrast modes, with the focus
  ring matching each
- Large hosts files stay responsive; the table shows the first 1000 matching rows
- The administrator helper writes only the system hosts file, never follows a symlink at the
  backup path, and replaces the file in one step
- macOS ships as a `.pkg` installer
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
