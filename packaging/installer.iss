; Inno Setup script for BeatMap Studio (https://jrsoftware.org/isinfo.php)
; Build the PyInstaller folder first (packaging\build_windows.bat), then:  iscc packaging\installer.iss
#define AppName "BeatMap Studio"
#define AppVersion "0.9.0"
#define AppExe "BeatMapStudio.exe"

[Setup]
AppId={{6F1E7C2B-3B8E-4D5A-9C61-4B4D53000001}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=BeatMap Studio
DefaultDirName={autopf}\BeatMap Studio
DefaultGroupName=BeatMap Studio
OutputDir=output
OutputBaseFilename=BeatMapStudio-{#AppVersion}-Setup
Compression=lzma2
SolidCompression=yes
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
LicenseFile=..\LICENSE

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"
Name: "assoc"; Description: "Open .bmsproj project files with BeatMap Studio"; GroupDescription: "File association:"

[Files]
Source: "..\dist\BeatMapStudio\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\BeatMap Studio"; Filename: "{app}\{#AppExe}"
Name: "{group}\User manual"; Filename: "{app}\_internal\docs\USER_MANUAL.md"
Name: "{group}\Uninstall BeatMap Studio"; Filename: "{uninstallexe}"
Name: "{autodesktop}\BeatMap Studio"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\.bmsproj"; ValueType: string; ValueName: ""; ValueData: "BeatMapStudio.Project"; Flags: uninsdeletevalue; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\BeatMapStudio.Project"; ValueType: string; ValueName: ""; ValueData: "BeatMap Studio project"; Flags: uninsdeletekey; Tasks: assoc
Root: HKA; Subkey: "Software\Classes\BeatMapStudio.Project\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#AppExe}"" ""%1"""; Tasks: assoc

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch BeatMap Studio"; Flags: nowait postinstall skipifsilent
