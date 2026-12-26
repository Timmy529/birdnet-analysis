; The Windows installer: Roost with its own copy of Python, for this user only, no administrator needed.
; Built by .github/workflows/release.yml, which puts everything that goes in it into build\app.
#ifndef Version
  #define Version "0.0.0"
#endif
[Setup]
AppId={{6B0A6C1E-3C1B-4B1C-9C55-3F0B6E6D7A21}
AppName=Roost
AppVersion={#Version}
AppVerName=Roost {#Version}
DefaultDirName={localappdata}\Programs\Roost
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
OutputDir=..\build
OutputBaseFilename=Roost-Setup
SetupIconFile=roost.ico
UninstallDisplayIcon={app}\roost.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
Source: "roost.ico"; DestDir: "{app}"; Flags: ignoreversion
[Icons]
Name: "{userprograms}\Roost"; Filename: "{app}\python\python.exe"; Parameters: """{app}\roost.py"""; WorkingDir: "{app}"; IconFilename: "{app}\roost.ico"
Name: "{userdesktop}\Roost"; Filename: "{app}\python\python.exe"; Parameters: """{app}\roost.py"""; WorkingDir: "{app}"; IconFilename: "{app}\roost.ico"
[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\roost.py"""; WorkingDir: "{app}"; Description: "Start Roost now"; Flags: postinstall nowait skipifsilent
[UninstallDelete]
; the data folder stays: it holds the detections, the corrections and the saved clips
Type: filesandordirs; Name: "{app}\roost"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\.update"
