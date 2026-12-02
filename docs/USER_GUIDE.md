# User guide

A short guide to every part of the app. The [feature list](FEATURES.md) gives the overview, and the
[README](../README.md#installation) covers installing and uninstalling.

- [Before you start](#before-you-start)
- [Hosts](#hosts)
- [Domain tools](#domain-tools)
- [Profiles](#profiles)
- [Ports](#ports)
- [Routes](#routes)
- [Settings and About](#settings-and-about)
- [Keyboard shortcuts](#keyboard-shortcuts)
- [Saving, permissions and your data](#saving-permissions-and-your-data)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

## Before you start

Start the app as a normal user. The window has five tabs: **Hosts**, **Domain tools**, **Profiles**,
**Ports** and **Routes**. The bar at the bottom shows the result of the last action and holds **Flush DNS**.

The app asks for your password, or an administrator confirmation on Windows, only when an action
needs it. If you cancel that prompt, nothing changes.

## Hosts

![Hosts tab](images/main-light.png)

The table lists every active entry of the hosts file. Type in the search box to match part of an IP
address or a host name. The buttons below it show all, blocked or not blocked entries, and the list
on the right filters IPv4 or IPv6.

| Task | How |
|------|-----|
| Add | **Add entry**, then an IPv4 address, an IPv6 address or both, and a host name |
| Block | **Block host**, then the host name |
| Edit | select a row and choose **Edit**, or double-click it |
| Delete or unblock | select rows (Ctrl or Shift for several; Cmd on macOS) and choose the button |
| Flush DNS | **Flush DNS** |
| Re-read the file | **Reload** |

While editing, clearing one address removes that line. Blocking a host that is blocked for one
address family adds the missing one. An identical entry is never added twice. If the host exists you
are asked to **Override** it; if the address exists you can **Replace** those lines, **Keep both**
or cancel.

In the add and edit window, press the arrow in a field or the Down key to see what you used before.
Choosing a known host fills its addresses when both address fields are empty.

Removing `localhost` can break your system, so the app warns you first. Entries that belong to an
active profile are changed on the **Profiles** tab.

## Domain tools

![Domain tools, by domain](images/domain.png)

| Task | How |
|------|-----|
| See where a domain points | **Domain tools** tab, type a name or paste a URL, then **Resolve** |
| Test the server | after resolving, pick a port and choose **Test connection** |
| Test a server by IP alone | **Domain tools**, **By IP address**, then **Test connection** |
| Try an address before mapping it | type the domain and the IP, **Test connection**, then **Add to hosts** |

Choose **Copy** beside an address to put it on the clipboard. The timeout at the bottom applies to
lookups and tests, and is remembered.

### How lookups and tests work

**Resolve** asks the operating system's own resolver, the same call other programs use, so the
hosts file and the system DNS cache apply. No external tool or web service is involved; looking up
a name that is not in the hosts file sends a normal DNS query. A browser can get a different answer
if it uses Secure DNS, its own cache or a proxy.

For answers from DNS it also shows the server in use, its host name and the network, read with the
system's own tools: `resolvectl` on Linux, `scutil` on macOS and PowerShell on Windows. No system
confirms which server produced a particular answer, so this is the server set up for that network.
Linux also says whether the answer came from the cache. A lookup stops waiting after the timeout,
5 seconds unless you choose another.

**Test connection** connects to the address in the IP field and presents the domain name to it.
Resolving fills in the first address and the field lists all of them. The port list can be searched
by number or service name. With your own address nothing
in the hosts file changes, so you can check a server before mapping the name to it; **Add to hosts**
then opens the add form filled in. Ports 443 and 8443 check TCP, TLS, the certificate and HTTP; 80
and 8080 check TCP and HTTP; other ports check TCP only. It sends one `HEAD /` request, does not
follow redirects, and sends nothing over a connection whose certificate is not trusted. Blocked
names are never contacted. Everything uses the Python standard library, and proxies are not used.

**By IP address** tests a server without a domain name. It shows the reverse DNS name, checks the
certificate chain and expiry, and lists the names the certificate was issued for instead of matching
one.

## Profiles

A profile is a saved list of `IP name [name...]` lines. One can be active at a time. Switching it on
adds a marked block to the hosts file:

```
# >>> NetAide profile: dev
10.0.0.5    api.shop.test
# <<< NetAide profile
```

A line of yours that names one of the same hosts is commented out with `# [NetAide off]`,
because the system would use it first; other names on that line keep working from inside the block.
Switching to another profile or to **None** restores those lines exactly. `localhost` cannot be put
in a profile. The active profile is read from the hosts file itself; changes made to the block by
hand are reported, and damaged markers stop any switching until you fix them. Switch profiles off
before uninstalling if you do not want the block to stay.

![Profiles tab](images/profiles.png)

To create one, choose **New profile**, give it a name of up to 40 letters, digits, spaces, `.`, `_`
or `-`, and enter one `IP name [name...]` line per entry. Lines starting with `#` are comments. A
mistake is reported with its line number. Selecting a profile shows what will change and asks before
saving.

When the hosts file no longer matches the saved profile, the tab offers **Apply saved profile** or
**Keep file's lines**.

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

![Ports tab](images/ports.png)

| Task | How |
|------|-----|
| Free a busy port | **Ports** tab, type the port number, select the row, **Stop process** |
| See who holds an unknown port | **Ports** tab, **Show all (admin)** |

## Routes

Routes let you reach a program on this computer by a name over HTTPS instead of `localhost:3000`.
Add a route such as `app.test` with the port the program listens on, and open `https://app.test/`.
Names must end in `.test` or `.localhost`. The program itself speaks plain HTTP; the proxy adds the
HTTPS. Ports 80 and 443 are used by the proxy, so a route cannot point at them.

**Set up** (once) makes a certificate on your computer, valid only for `.test` and `.localhost`, and
trusts it in the system and in Chrome and Firefox. It asks for your administrator password once.
The checklist at the top shows what is done. Restart your browsers after the first setup.

**Start proxy** starts the private proxy. If a `.test` name is not in the hosts file, NetAide asks
once and adds all of them in one save; `.localhost` names need no entry. The proxy runs only while
NetAide is open. If ports 80 or 443 are in use, the message names the program that holds them; stop
it on the **Ports** tab.

Changing a route while the proxy runs restarts it, which ends open connections such as WebSockets.
**Turn off** keeps a route but takes it out of the proxy. Removing a route does not remove its line
in the hosts file; do that on the **Hosts** tab.

**Remove proxy setup** stops the proxy, takes the certificate out of the system and your browsers,
and deletes the certificate and its key. Your routes and hosts lines stay. If you cancel the
password prompt, nothing is deleted, so you can try again.

| Task | How |
|------|-----|
| Reach a program as `https://app.test` | **Routes** tab, **Set up**, **Add route**, **Start proxy** |
| Stop trusting the certificate | **Routes** tab, **Remove proxy setup** |

## Settings and About

**Settings** chooses the appearance (System, Light, Dark or High contrast) and the text size.
**About** shows the version, the developer, the source code and where to report a problem.

## Keyboard shortcuts

On macOS use Cmd in place of Ctrl.

| Keys | Action |
|------|--------|
| Ctrl+N | Add an entry |
| Ctrl+B | Block a host |
| Ctrl+F | Search |
| Ctrl+A | Select all text in a field |
| Ctrl+L | Check a domain |
| Ctrl+1 to Ctrl+5 | Hosts, Domain tools, Profiles, Ports and Routes tabs |
| Enter | Edit the selected row |
| Delete | Delete or unblock the selection |
| Ctrl+R, F5 | Reload the file or the port list |
| Ctrl+Shift+F | Flush DNS |
| Ctrl+Plus, Ctrl+Minus, Ctrl+0 | Text size |
| Ctrl+Comma | Settings |
| F1 | Shortcut list |

## Saving, permissions and your data

| System | Hosts file | Permission prompt | DNS flush |
|--------|------------|-------------------|-----------|
| Linux | `/etc/hosts` | polkit (`pkexec`), for save and flush | `resolvectl flush-caches`, `nscd -i hosts`, `HUP` to `dnsmasq`; succeeds if any works |
| macOS | `/etc/hosts` | system password dialog, for save and flush | `dscacheutil -flushcache` and `killall -HUP mDNSResponder` |
| Windows | `%SystemRoot%\System32\drivers\etc\hosts` | UAC, for save only | `ipconfig /flushdns` |

The window runs without elevated rights. Saving starts a small helper as administrator. It writes
only the system hosts file, checks the new content against a hash, and replaces the file in one
step.

### Safety

- The previous file is copied to `hosts.netaide.bak`, next to the hosts file, before each
  save. It holds one version.
- A symbolic link in place of the backup is replaced, never written through.
- Nothing is saved if the file changed since the app last read it.
- Comments and blank lines are kept. A line you edit or delete from is re-spaced.

### Your data

History is stored per user, up to 5000 records, and never leaves your computer. Delete the files to
reset the app.

| System | Folder (`history.json`, `settings.json`, `lookups.json`, `profiles.json`) |
|--------|--------|
| Linux | `~/.local/share/netaide/` |
| macOS | `~/Library/Application Support/NetAide/` |
| Windows | `%APPDATA%\NetAide\` |

To use another file instead of the system hosts file, start the app with
`netaide --hosts-file path/to/file`.

If you used the app under its former name, Hosts Manager, your history, settings and profiles are
copied to the new folder the first time NetAide starts. The old folder is left in place.

## Troubleshooting

| Problem | What to try |
|---------|-------------|
| A browser still opens the old address | **Flush DNS**, then restart the browser; check whether it uses Secure DNS or a proxy |
| Saving says the file was changed by something else | Choose **Reload**, then make the change again |
| Saving fails on Windows | Allow the app in your security software |
| No password prompt appears on Linux | Install polkit, which provides `pkexec` |
| A lookup gets no answer | Check your connection or choose a longer timeout |
| A port is taken but not listed | **Ports**, then **Show all (admin)** |
| A stopped program comes back | Stop the service or container that starts it |
| The Routes tab asks for a package | Install `python3-cryptography` 41 or newer, as the tab says |
| Start proxy says a port is in use | Stop the program it names on the **Ports** tab |
| A browser warns about the certificate | **Set up** again, then restart the browser |

## Limitations

- Blocking covers the exact name, not its subdomains.
- The table shows the first 1000 matching rows; search to reach the others.
- Commented-out entries are not listed.
- Routes: only `.test` and `.localhost` names, HTTP programs behind the proxy, and no routes to
  ports 80 and 443.
- Routes: Chrome and Firefox are set up automatically on Linux only. On macOS and Windows the
  system trusts the certificate, which covers most browsers; Firefox may still warn.
- Routes: the proxy on Windows and macOS, and starting it without administrator rights on macOS,
  have not been tested on those systems yet.
- Browsers can keep their own DNS cache; restart the browser if it still uses an old address.
- Windows security software may block changes to the hosts file.
- Screen readers cannot read Tkinter windows.
- Development and manual testing happen on Linux. Windows and macOS have had less testing; reports
  are welcome.
