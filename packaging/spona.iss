; The installer, which is also the updater and the uninstaller. Built by packaging/build.py:
;   ISCC /DAppVersion=0.6.0 packaging\spona.iss
; Spona installs for one user, so neither it nor an update asks for an administrator.

#ifndef AppVersion
  #error Give the version: ISCC /DAppVersion=0.6.0 packaging\spona.iss
#endif

[Setup]
AppId={{1E204C34-5F40-4E12-99DE-16A19C23A344}
AppName=Spona
AppVersion={#AppVersion}
AppVerName=Spona {#AppVersion}
AppPublisher=spixyy7
AppPublisherURL=https://github.com/spixyy7/spona
AppSupportURL=https://github.com/spixyy7/spona/issues
AppUpdatesURL=https://github.com/spixyy7/spona/releases/latest
VersionInfoVersion={#AppVersion}
DefaultDirName={autopf}\Spona
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
DisableProgramGroupPage=yes
DisableReadyPage=yes
SetupIconFile=..\assets\spona.ico
UninstallDisplayIcon={app}\Spona.exe
UninstallDisplayName=Spona
WizardStyle=modern dynamic
Compression=lzma2/max
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=Spona-Setup-{#AppVersion}
SetupMutex=SponaSetup
; Closing Spona is done below: first politely, then by force.
CloseApplications=no
RestartApplications=no

[Messages]
ConfirmUninstall=Uninstall %1?%n%nIf %1 is open, it is closed first. Your screenshots stay.
FinishedLabel=[name] is installed. You find it in the Start menu.

[Tasks]
Name: desktopicon; Description: "Put a shortcut on the desktop"

[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\build\app\Spona\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Spona"; Filename: "{app}\Spona.exe"; WorkingDir: "{%USERPROFILE}"; AppUserModelID: "Spona.AdbTool"; Comment: "Screenshots from your Android phones in one click"
Name: "{autodesktop}\Spona"; Filename: "{app}\Spona.exe"; WorkingDir: "{%USERPROFILE}"; AppUserModelID: "Spona.AdbTool"; Tasks: desktopicon

[Run]
Filename: "{app}\Spona.exe"; WorkingDir: "{%USERPROFILE}"; Description: "Open Spona"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Spona.exe"; WorkingDir: "{%USERPROFILE}"; Flags: nowait; Check: IsUpdate

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{%TEMP}\Spona"

[Code]
type
  TProcess = record
    Size, Usage, Id, Heap, Module, Threads, Parent: DWORD;
    Priority: Longint;
    Flags: DWORD;
    Name: array[0..259] of Char;
  end;

function CreateToolhelp32Snapshot(Flags, Id: DWORD): THandle;
  external 'CreateToolhelp32Snapshot@kernel32.dll stdcall';
function Process32First(Snapshot: THandle; var Process: TProcess): Integer;
  external 'Process32FirstW@kernel32.dll stdcall';
function Process32Next(Snapshot: THandle; var Process: TProcess): Integer;
  external 'Process32NextW@kernel32.dll stdcall';
function CloseHandle(Handle: THandle): Integer;
  external 'CloseHandle@kernel32.dll stdcall';

function IsUpdate: Boolean;
begin
  Result := ExpandConstant('{param:UPDATED|0}') = '1';
end;

function NameOf(const Process: TProcess): String;
var
  I: Integer;
begin
  Result := '';
  I := 0;
  while (I < 260) and (Ord(Process.Name[I]) <> 0) do
  begin
    Result := Result + Process.Name[I];
    I := I + 1;
  end;
end;

function SponaIsOpen: Boolean;
var
  Snapshot: THandle;
  Process: TProcess;
  More: Integer;
begin
  Result := False;
  Snapshot := CreateToolhelp32Snapshot(2, 0);
  Process.Size := 556;
  More := Process32First(Snapshot, Process);
  while (More <> 0) and not Result do
  begin
    Result := CompareText(NameOf(Process), 'Spona.exe') = 0;
    More := Process32Next(Snapshot, Process);
  end;
  CloseHandle(Snapshot);
end;

procedure WaitForSpona(Seconds: Integer);
var
  Left: Integer;
begin
  Left := Seconds * 4;
  while (Left > 0) and SponaIsOpen do
  begin
    Sleep(250);
    Left := Left - 1;
  end;
end;

{ Asks Spona to close, so it saves its window place, and ends it if it is still open after that. }
procedure CloseSpona;
var
  Code: Integer;
begin
  if not SponaIsOpen then
    Exit;
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM Spona.exe', '', SW_HIDE, ewNoWait, Code);
  WaitForSpona(5);
  if SponaIsOpen then
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM Spona.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
    WaitForSpona(5);
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseSpona;
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data: String;
begin
  if CurUninstallStep = usUninstall then
    CloseSpona;
  if CurUninstallStep = usPostUninstall then
  begin
    Data := ExpandConstant('{userappdata}\Spona');
    if DirExists(Data) and not UninstallSilent then
      if MsgBox('Delete your Spona settings and saved PINs too?' + #13#10#13#10 + 'Choose No if you want to install Spona again later.', mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
  end;
end;
