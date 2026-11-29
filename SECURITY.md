# Security policy

Hosts Manager runs a helper with administrator rights, so please report security problems privately.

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

The Ports tab runs with your own rights. It stops only processes of your user and never asks for
administrator rights.

Only the latest release receives fixes.
