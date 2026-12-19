#ifndef AppVersion
  #define AppVersion "0.5.1"
#endif

#define AppName "Genshin Companion"
#define AppExeName "GenshinCompanion.exe"

[Setup]
AppId={{8F6E2C59-2B8F-4A8D-9C64-67C9A23D4E10}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Genshin Companion
DefaultDirName={localappdata}\Programs\GenshinCompanion
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\release
OutputBaseFilename=GenshinCompanion-Setup-{#AppVersion}
SetupIconFile=..\frontend\public\favicon.ico
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
CloseApplicationsFilter={#AppExeName}
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\GenshinCompanion\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(AppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
Filename: "{app}\{#AppExeName}"; Flags: nowait postinstall skipifnotsilent; Check: ShouldAutoRelaunchAfterUpdate

[Code]
function SetEnvironmentVariableW(lpName: String; lpValue: String): Boolean;
  external 'SetEnvironmentVariableW@kernel32.dll stdcall';

function StopInstalledApp(const TargetExe: String): Boolean;
var
  PsExe: String;
  PsScript: String;
  Params: String;
  ResultCode: Integer;
begin
  if not FileExists(TargetExe) then
  begin
    Result := True;
    Exit;
  end;

  PsExe := ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe');
  if not FileExists(PsExe) then
  begin
    Result := False;
    Exit;
  end;

  PsScript :=
    '$ErrorActionPreference=''Stop''; ' +
    'if ([string]::IsNullOrWhiteSpace($env:GC_STOP_TARGET)) { exit 1 }; ' +
    '$target=[System.IO.Path]::GetFullPath($env:GC_STOP_TARGET); ' +
    'function Get-TargetPids { ' +
      '@(Get-CimInstance Win32_Process -Filter ''Name=''''{#AppExeName}'''''' | ' +
      'Where-Object { $_.ExecutablePath -and [System.IO.Path]::GetFullPath($_.ExecutablePath).Equals($target,[System.StringComparison]::OrdinalIgnoreCase) } | ' +
      'ForEach-Object { [int]$_.ProcessId }) ' +
    '}; ' +
    'function Test-TargetUnlocked { ' +
      'if (-not (Test-Path -LiteralPath $target)) { return $true }; ' +
      'try { ' +
        '$fs=[System.IO.File]::Open($target,[System.IO.FileMode]::Open,[System.IO.FileAccess]::ReadWrite,[System.IO.FileShare]::None); ' +
        '$fs.Dispose(); ' +
        'return $true ' +
      '} catch { return $false } ' +
    '}; ' +
    '$pids=Get-TargetPids; ' +
    'if ($pids.Count -gt 0) { ' +
      'foreach ($p in $pids) { ' +
        '$ev=$null; ' +
        'if ([System.Threading.EventWaitHandle]::TryOpenExisting(''Local\GenshinCompanion_Shutdown_PID_''+$p,[ref]$ev)) { ' +
          'try { [void]$ev.Set() } finally { $ev.Dispose() } ' +
        '}; ' +
        'try { ' +
          '$proc=Get-Process -Id $p -ErrorAction SilentlyContinue; ' +
          'if ($proc -and $proc.MainWindowHandle -ne [IntPtr]::Zero) { [void]$proc.CloseMainWindow() } ' +
        '} catch {} ' +
      '}; ' +
      '$deadline=[DateTime]::UtcNow.AddSeconds(5); ' +
      'while ([DateTime]::UtcNow -lt $deadline) { ' +
        '$pids=Get-TargetPids; ' +
        'if ($pids.Count -eq 0) { break }; ' +
        'Start-Sleep -Milliseconds 150 ' +
      '}; ' +
      'if ($pids.Count -gt 0) { ' +
        'foreach ($p in $pids) { ' +
          'try { Stop-Process -Id $p -Force -ErrorAction SilentlyContinue } catch {} ' +
        '}; ' +
        '$forceDeadline=[DateTime]::UtcNow.AddSeconds(3); ' +
        'while ([DateTime]::UtcNow -lt $forceDeadline) { ' +
          '$pids=Get-TargetPids; ' +
          'if ($pids.Count -eq 0) { break }; ' +
          'Start-Sleep -Milliseconds 150 ' +
        '} ' +
      '}; ' +
      'if ((Get-TargetPids).Count -gt 0) { exit 1 } ' +
    '}; ' +
    '$lockDeadline=[DateTime]::UtcNow.AddSeconds(2); ' +
    'while ([DateTime]::UtcNow -lt $lockDeadline) { ' +
      'if (Test-TargetUnlocked) { exit 0 }; ' +
      'Start-Sleep -Milliseconds 150 ' +
    '}; ' +
    'if (Test-TargetUnlocked) { exit 0 } else { exit 1 }';

  if not SetEnvironmentVariableW('GC_STOP_TARGET', TargetExe) then
  begin
    Result := False;
    Exit;
  end;
  try
    Params := '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -Command "' + PsScript + '"';
    Result := Exec(PsExe, Params, '', SW_HIDE, ewWaitUntilTerminated, ResultCode) and (ResultCode = 0);
  finally
    SetEnvironmentVariableW('GC_STOP_TARGET', '');
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  if not StopInstalledApp(ExpandConstant('{app}\{#AppExeName}')) then
  begin
    Result :=
      'Unable to stop or unlock the currently installed Genshin Companion executable cleanly.' + #13#10#13#10 +
      'Please right-click the Genshin Companion system tray icon, choose Quit, close any program using the file, and run Setup again.';
    Exit;
  end;
  Result := '';
end;

function EnsureInstalledAppReadyForRemoval(const TargetExe: String): Boolean;
begin
  while not StopInstalledApp(TargetExe) do
  begin
    if UninstallSilent then
    begin
      Result := False;
      Exit;
    end;
    if MsgBox(
      'Unable to close or unlock the installed Genshin Companion executable:' + #13#10 +
      TargetExe + #13#10#13#10 +
      'Please quit Genshin Companion from the system tray and close any program using this file, then click Retry.',
      mbError,
      MB_RETRYCANCEL
    ) = IDCANCEL then
    begin
      Result := False;
      Exit;
    end;
  end;
  Result := True;
end;

function InitializeUninstall(): Boolean;
begin
  Result := EnsureInstalledAppReadyForRemoval(ExpandConstant('{app}\{#AppExeName}'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  UserDataDir: String;
  ShouldDeleteData: Boolean;
begin
  if CurUninstallStep = usUninstall then
  begin
    if not EnsureInstalledAppReadyForRemoval(ExpandConstant('{app}\{#AppExeName}')) then
    begin
      Abort;
    end;
  end
  else if CurUninstallStep = usPostUninstall then
  begin
    UserDataDir := ExpandConstant('{localappdata}\GenshinCompanion');
    if DirExists(UserDataDir) then
    begin
      if UninstallSilent then
      begin
        ShouldDeleteData := (ExpandConstant('{param:PURGEDATA|0}') = '1');
      end
      else
      begin
        ShouldDeleteData := (
          MsgBox(
            'Do you also want to delete all saved Genshin Companion user data?' + #13#10#13#10 +
            'This removes your pins, builds, timers, map cache, and settings in:' + #13#10 +
            UserDataDir + #13#10#13#10 +
            'Choose No if you plan to reinstall later and want to keep your progress.',
            mbConfirmation,
            MB_YESNO or MB_DEFBUTTON2
          ) = IDYES
        );
      end;

      if ShouldDeleteData then
      begin
        if not DelTree(UserDataDir, True, True, True) then
        begin
          Sleep(500);
          DelTree(UserDataDir, True, True, True);
        end;
        if DirExists(UserDataDir) and not UninstallSilent then
        begin
          MsgBox(
            'Some user data files could not be removed automatically because another program is still using them:' + #13#10 +
            UserDataDir,
            mbInformation,
            MB_OK
          );
        end;
      end;
    end;
  end;
end;

function ShouldAutoRelaunchAfterUpdate(): Boolean;
begin
  Result := (ExpandConstant('{param:AUTOSTART|0}') = '1');
end;
