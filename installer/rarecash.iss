; Rare Cash installer (Inno Setup 6). Built by .github/workflows/build-windows.yml
#define AppVer GetEnv("RARECASH_VERSION")
#if AppVer == ""
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{CAD65552-72CA-487F-AE15-A13D5909FB0D}
AppName=Rare Cash
AppVersion={#AppVer}
AppPublisher=Rare Cash
; per-user install: no admin rights, short path (no Windows long-path problems), writable for bot data
DefaultDirName={localappdata}\RareCash
DefaultGroupName=Rare Cash
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
OutputDir=..\dist_installer
OutputBaseFilename=RareCash-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\RareCash.exe
UninstallDisplayName=Rare Cash
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Desktop pe Rare Cash ka shortcut banao"; GroupDescription: "Shortcuts:"

[Files]
; updating keeps your data (bot.db, bot.yaml, .env, tokens, vpn, output, music) because those are not part of the installer
Source: "..\dist\RareCash\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion; \
  Excludes: "\bot.db,\bot.db-*,\.env,\bot.yaml,\bot.yaml.bak,\bot.example.yaml,\logs,\music,\output,\downloads,\uploads,\tokens,\vpn,\browser_profile*,\app_window,\client_secret*.json"

[Icons]
Name: "{group}\Rare Cash"; Filename: "{app}\RareCash.exe"; WorkingDir: "{app}"
Name: "{group}\Rare Cash folder"; Filename: "{app}"
Name: "{group}\Uninstall Rare Cash"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Rare Cash"; Filename: "{app}\RareCash.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\RareCash.exe"; Description: "Rare Cash abhi kholo"; WorkingDir: "{app}"; Flags: nowait postinstall skipifsilent
; auto-update from inside Rare Cash runs the installer silently with /LAUNCH=1: start the new version afterwards
Filename: "{app}\RareCash.exe"; WorkingDir: "{app}"; Flags: nowait; Check: LaunchAfterUpdate

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { a running Rare Cash (tray) keeps its files open: stop it before copying }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM RareCash.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  Sleep(1500);
  Result := '';
end;

function LaunchAfterUpdate: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:LAUNCH|0}') = '1');
end;
