; Inno Setup script: wraps dist\quadrafiles\ into Quadrafiles-<version>-setup.exe.
; Per-user install by default (no admin prompt); the user can pick all-users.
; Compile with: iscc /DAppVersion=1.0.1 packaging\windows\installer.iss
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{6C1E0B5A-3F5B-4C8E-9A57-2D7B0E4F8A11}
AppName=Quadrafiles
AppVersion={#AppVersion}
AppPublisher=JDonaghy
AppPublisherURL=https://github.com/JDonaghy/quadrafiles
DefaultDirName={autopf}\Quadrafiles
DefaultGroupName=Quadrafiles
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\..\dist
OutputBaseFilename=Quadrafiles-{#AppVersion}-setup
SetupIconFile=quadrafiles.ico
UninstallDisplayIcon={app}\quadrafiles.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; Flags: unchecked

[Files]
Source: "..\..\dist\quadrafiles\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Quadrafiles"; Filename: "{app}\quadrafiles.exe"
Name: "{autodesktop}\Quadrafiles"; Filename: "{app}\quadrafiles.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\quadrafiles.exe"; Description: "Launch Quadrafiles"; Flags: nowait postinstall skipifsilent
