# Features

A desktop toolkit that helps developers manage and troubleshoot local networking, from host
mappings and DNS to connections and ports. How to use each feature is in the
[user guide](USER_GUIDE.md).

## Hosts file

| Feature | What it does |
|---------|--------------|
| Entries | Add, edit and delete, with IPv4, IPv6 or both for one host |
| Blocking | Point a host to `0.0.0.0` and `::`, and unblock both in one step |
| Search and filters | Match part of an IP address or host name; filter by status and address type |
| Conflict checks | Warn and ask when a host or an address already exists |
| Suggestions | Offer hosts and addresses you used before |
| Safe saving | Keep a backup, refuse to overwrite outside changes, replace the file in one step |
| DNS flush | After every change, and on demand |

## Domain lookup and connection tests

| Feature | What it does |
|---------|--------------|
| Lookup | Show the addresses this computer resolves a name to, and how long it took |
| Answer source | Say whether the hosts file, a block or DNS answered, and which DNS server is set up |
| Connection test | Open port, TLS version, certificate expiry and issuer, HTTP status and redirect |
| Timing | Time spent on DNS, TCP, TLS and the server |
| Test before mapping | Test your own address under a domain name, then add it to the hosts file |
| Test by IP address | Reverse DNS name, certificate trust, expiry and the names it covers |
| Port list | Common services, searchable by number or name; any port can be typed |
| Timeout | 2 to 60 seconds |

## Profiles

| Feature | What it does |
|---------|--------------|
| Saved sets | Keep sets of entries such as dev, staging and prod |
| One-step switch | Put one set into the hosts file, or none |
| Your lines kept | Turn off lines that name the same host, and restore them exactly |
| Change detection | Report when the profile lines were edited by hand |
| Management | Create, edit, duplicate and delete |

## Ports

| Feature | What it does |
|---------|--------------|
| Listening ports | Every listening TCP port with address, process, PID and user |
| Details | The command and folder of the selected process |
| Search | By port, process, command, user or address |
| Free port check | Say whether a port number is free |
| Stop | End your own process, with **Force stop** if it does not respond |
| Administrator view | Read every owner, and stop another user's process |
| Docker and services | Show the right stop command, ready to copy |
| Protection | Never stop parts of the operating system or the app itself |

## Application

- Linux, macOS and Windows
- Light, dark, high contrast and follow-the-system appearance
- Text size from 100% to 150%
- Keyboard control, with a shortcut list
- Runs as a normal user; asks for administrator rights only for the action that needs them
- Your history, settings and profiles stay on your computer
