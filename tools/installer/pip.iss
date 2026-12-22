; Inno Setup script for the Pipsphere installer (ADR-034). Built by tools\build_exe.ps1:
;   ISCC.exe /DAppVersion=1.0.0 tools\installer\pip.iss  ->  build\app\Pipsphere-Setup-<version>.exe
; Installs Pipsphere.exe (PyInstaller one-folder build in build\app\dist\Pipsphere) per user, no admin prompt by default.
; The user's data (%LOCALAPPDATA%\PIP) is never removed by the uninstaller.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define Root AddBackslash(SourcePath) + "..\.."

[Setup]
AppId={{6B1C2E7A-4F0D-4C8E-9C1B-7E2A5D3F9A41}
AppName=Pipsphere
AppVersion={#AppVersion}
AppVerName=Pipsphere {#AppVersion}
AppPublisher=Pipsphere
DefaultDirName={autopf}\Pipsphere
DefaultGroupName=Pipsphere
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#Root}\build\app
OutputBaseFilename=Pipsphere-Setup-{#AppVersion}
SetupIconFile={#Root}\tools\pip.ico
UninstallDisplayIcon={app}\Pipsphere.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "Create a &Desktop shortcut"; GroupDescription: "Shortcuts:"
Name: "autostart"; Description: "Start Pipsphere with &Windows (in the tray)"; GroupDescription: "Shortcuts:"
Name: "gpu"; Description: "Download &GPU speech for the NVIDIA graphics card (~1.3 GB, much faster speech-to-text)"; GroupDescription: "Speech:"; Check: HasNvidiaGpu

[Files]
Source: "{#Root}\build\app\dist\Pipsphere\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "{#Root}\LICENSE"; DestDir: "{app}"; DestName: "LICENSE.txt"; Flags: ignoreversion
Source: "{#Root}\THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
; The app was called PIP.exe before 1.5. AI assistants set up then start "PIP.exe --mcp": over an old version, the same
; program is also installed under that name, so their settings keep working (ADR-077).
Source: "{#Root}\build\app\dist\Pipsphere\Pipsphere.exe"; DestDir: "{app}"; DestName: "PIP.exe"; Flags: ignoreversion; Check: HadOldName

[InstallDelete]
; the voice engine up to 1.4: it is an optional download now and must not stay behind (ADR-080)
Type: filesandordirs; Name: "{app}\_internal\piper"
Type: filesandordirs; Name: "{app}\_internal\piper_tts-*"
; the shortcuts' names before 1.5 (the startup one is renamed by the app itself: it may be the user's own choice)
Type: files; Name: "{autoprograms}\PIP Companion.lnk"
Type: files; Name: "{autodesktop}\PIP Companion.lnk"

[Icons]
Name: "{autoprograms}\Pipsphere"; Filename: "{app}\Pipsphere.exe"; Comment: "Private meeting notes and a focus planner"
Name: "{autodesktop}\Pipsphere"; Filename: "{app}\Pipsphere.exe"; Tasks: desktopicon; Comment: "Private meeting notes and a focus planner"
; Same name as the tray menu's "Start with Windows" (service/desktop.py), so the menu shows it ticked.
Name: "{userstartup}\Pipsphere"; Filename: "{app}\Pipsphere.exe"; Parameters: "--background"; Tasks: autostart

[Run]
Filename: "{app}\Pipsphere.exe"; Parameters: "--install-gpu"; Description: "Open Pipsphere and download GPU speech"; Tasks: gpu; Flags: nowait postinstall skipifsilent
Filename: "{app}\Pipsphere.exe"; Description: "Open Pipsphere"; Tasks: not gpu; Flags: nowait postinstall skipifsilent
; Auto-update (ADR-056): PIP runs this installer with /VERYSILENT /update=1 /relaunch=show|background and quits;
; setup waits for it to be gone (InitializeSetup), keeps the user's data and tasks, and starts PIP again.
Filename: "{app}\Pipsphere.exe"; Parameters: "{code:RelaunchArgs}"; Flags: nowait; Check: IsUpdate

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/im Pipsphere.exe /f"; Flags: runhidden; RunOnceId: "StopPipsphere"
Filename: "{sys}\taskkill.exe"; Parameters: "/im PIP.exe /f"; Flags: runhidden; RunOnceId: "StopPIP"; Check: HadOldName

[UninstallDelete]
Type: files; Name: "{userstartup}\Pipsphere.lnk"
Type: files; Name: "{userstartup}\PIP Companion.lnk"

[Code]
function HadOldName(): Boolean;
begin
  Result := FileExists(ExpandConstant('{app}\PIP.exe'));
end;

function HasNvidiaGpu(): Boolean;
begin
  { nvidia-smi ships with every NVIDIA driver }
  Result := FileExists(ExpandConstant('{sys}\nvidia-smi.exe'));
end;

{ ---- auto-update (ADR-056) ---- }
function IsUpdate(): Boolean;
begin
  Result := ExpandConstant('{param:update|0}') = '1';
end;

function RelaunchArgs(Param: String): String;
begin
  if ExpandConstant('{param:relaunch|background}') = 'show' then
    Result := '--updated'
  else
    Result := '--updated --background';
end;

function InitializeSetup(): Boolean;
var
  I: Integer;
begin
  Result := True;
  { PIP quits right after starting this installer; its single-instance mutex (service/desktop.py) is gone once it has
    closed the board's port and its window - wait up to 60 s, then CloseApplications closes what is left }
  if IsUpdate() then
    for I := 1 to 120 do
    begin
      if not CheckForMutexes('Local\PIPCompanion.18421.Instance') then
        Break;
      Sleep(500);
    end;
end;
