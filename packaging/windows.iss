#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3B2C7A-5D41-4E8B-9C6F-2A1D7E4B9C30}
AppName=Hosts Manager
AppVersion={#AppVersion}
AppPublisher=Md Rasel Khan
AppContact=mdraselkhanparla@gmail.com
DefaultDirName={autopf}\Hosts Manager
DisableProgramGroupPage=yes
; Program Files keeps the executable, which later runs as administrator, protected from edits.
PrivilegesRequired=admin
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=HostsManager-Setup-{#AppVersion}
SetupIconFile=..\build\icons\hosts-manager.ico
UninstallDisplayIcon={app}\HostsManager.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\dist\HostsManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Hosts Manager"; Filename: "{app}\HostsManager.exe"
Name: "{autodesktop}\Hosts Manager"; Filename: "{app}\HostsManager.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\HostsManager.exe"; Description: "{cm:LaunchProgram,Hosts Manager}"; Flags: nowait postinstall skipifsilent runasoriginaluser
