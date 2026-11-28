; Inno Setup script: per-user installer (no administrator rights needed).
; Build after PyInstaller:  iscc packaging\ondina.iss
#define AppVersion GetEnv("ONDINA_VERSION")
#if AppVersion == ""
  #define AppVersion "0.2.0"
#endif

[Setup]
AppId={{6E3D1F7A-3B52-4C8E-9A61-0D7F2C1B8E45}
AppName=Ondina
AppVersion={#AppVersion}
AppPublisher=Ondina
AppPublisherURL=https://github.com/gianmarco112/ondina
DefaultDirName={localappdata}\Programs\Ondina
DefaultGroupName=Ondina
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=Ondina-{#AppVersion}-setup
SetupIconFile=ondina.ico
UninstallDisplayIcon={app}\Ondina.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
LicenseFile=..\LICENSE

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "italian"; MessagesFile: "compiler:Languages\Italian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\Ondina\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Ondina"; Filename: "{app}\Ondina.exe"
Name: "{autodesktop}\Ondina"; Filename: "{app}\Ondina.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Ondina.exe"; Description: "{cm:LaunchProgram,Ondina}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{cmd}"; Parameters: "/c taskkill /im Ondina.exe /f"; Flags: runhidden; RunOnceId: "StopOndina"

[Registry]
; Remove "Start with Windows" when uninstalling (Ondina sets it itself).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "Ondina"; Flags: uninsdeletevalue dontcreatekey
