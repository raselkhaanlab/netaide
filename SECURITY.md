# Security policy

NetAide runs a helper with administrator rights, so please report security problems privately.

Email <mdraselkhanparla@gmail.com> with the steps to reproduce and the affected version and system.
Do not open a public issue until a fix is available.

## Trust boundary

The helper runs as administrator only after you approve the system prompt, and writes only the
system hosts file. Its code is as trustworthy as the files it comes from:

- The Linux package and the Windows installer place them where only an administrator can change
  them.
- The macOS package installs the app owned by the system. An administrator account can still
  replace the whole app in Applications.
- Running from source leaves the code editable by any program running as you. Use it for
  development only.

The Ports tab runs with your own rights until you choose **Show all (admin)** or **Stop (admin)**.
A second helper then does one of two things: list the listening TCP ports, or stop one process that
is listening. It looks the process up again itself and refuses parts of the operating system, Docker,
system services, the app, and a process number that now belongs to another program. Command lines
of other users, which can contain secrets, are shown on screen and never saved. On Windows the
helper returns its answer over a connection on this computer.

The Linux package installs both helpers as root-owned programs in `/usr/libexec/netaide/`, named
by a polkit policy so that the password prompt says what is asked for. The policy asks for an
administrator password every time. A run from source passes the helper's code on the command line
instead, and the prompt shows that command.

Only the latest release receives fixes.
