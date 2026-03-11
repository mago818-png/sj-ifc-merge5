; IFCmerge Windows Installer
; Built with Inno Setup 6.x
; Download Inno Setup: https://jrsoftware.org/isinfo.php

#define MyAppName      "IFCmerge"
#define MyAppVersion   "2.0"
#define MyAppPublisher "IFCmerge"
#define MyAppURL       "https://github.com/your-repo/ifcmerge"
#define MyAppExeName   "IFCmerge.exe"
#define MyAppDesc      "IFC Merger for Corenet X / IFCSG — Large File Edition"

[Setup]
AppId={{8F3A2C1D-4B7E-4F9A-B2D6-1E5C8A3F7B9E}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
AppComments={#MyAppDesc}
DefaultDirName={autopf}\IFCmerge
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=LICENSE.txt
OutputDir=installer_output
OutputBaseFilename=IFCmerge_Setup_v2.0
SetupIconFile=assets\icon.ico
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
WizardResizable=yes
DisableProgramGroupPage=no
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} {#MyAppVersion}
VersionInfoVersion=2.0.0.0
VersionInfoDescription={#MyAppDesc}
VersionInfoProductName={#MyAppName}
VersionInfoProductVersion=2.0.0.0
MinVersion=10.0
ArchitecturesAllowed=x64
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";    Description: "{cm:CreateDesktopIcon}";    GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 6.1

[Files]
; Main executable (produced by PyInstaller)
Source: "dist\IFCmerge.exe";  DestDir: "{app}";  Flags: ignoreversion

; Documentation
Source: "README.md";           DestDir: "{app}";  Flags: ignoreversion
Source: "LICENSE.txt";         DestDir: "{app}";  Flags: ignoreversion

; Associate .ifc files optionally
; Source: "assets\ifc_icon.ico"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
; Start Menu
Name: "{group}\{#MyAppName}";                    Filename: "{app}\{#MyAppExeName}"; Comment: "{#MyAppDesc}"
Name: "{group}\{cm:UninstallProgram,{#MyAppName}}"; Filename: "{uninstallexe}"

; Desktop shortcut (optional)
Name: "{autodesktop}\{#MyAppName}";              Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; Comment: "{#MyAppDesc}"

[Registry]
; Optional: Register .ifc file association
Root: HKCU; Subkey: "Software\Classes\.ifc";                    ValueType: string; ValueName: ""; ValueData: "IFCmerge.IFCFile"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Classes\IFCmerge.IFCFile";        ValueType: string; ValueName: ""; ValueData: "IFC File"; Flags: uninsdeletekey
Root: HKCU; Subkey: "Software\Classes\IFCmerge.IFCFile\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\{#MyAppExeName}"" ""%1"""

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}"

[Code]
// Optional: check for existing installation
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
