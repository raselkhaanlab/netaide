#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{8F3B2C7A-5D41-4E8B-9C6F-2A1D7E4B9C30}
AppName=NetAide
AppVersion={#AppVersion}
AppPublisher=Md Rasel Khan
AppContact=mdraselkhanparla@gmail.com
DefaultDirName={autopf}\NetAide
DisableProgramGroupPage=yes
; Program Files keeps the executable, which later runs as administrator, protected from edits.
PrivilegesRequired=admin
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=NetAide-Setup-{#AppVersion}
SetupIconFile=..\build\icons\netaide.ico
UninstallDisplayIcon={app}\NetAide.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "..\dist\NetAide\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\NetAide"; Filename: "{app}\NetAide.exe"
Name: "{autodesktop}\NetAide"; Filename: "{app}\NetAide.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\NetAide.exe"; Description: "{cm:LaunchProgram,NetAide}"; Flags: nowait postinstall skipifsilent runasoriginaluser

[UninstallRun]
; The key of this certificate stays in the user's folder, so Windows must stop trusting it.
Filename: "{sys}\certutil.exe"; Parameters: "-delstore Root ""NetAide Local CA"""; Flags: runhidden; RunOnceId: "RemoveNetAideRoot"
