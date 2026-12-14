; Clip Factory installer. Compiled by packaging/build_windows.py (iscc /D... switches), never by hand.
;
;   Full installer  : ClipFactory-Setup.exe + ClipFactory-Setup-1.bin, -2.bin ... (DiskSpanning, each part < 2 GiB so every part can be
;                     a GitHub release asset). Keep all parts in the same folder — Setup finds them by itself.
;   Update installer: ClipFactory-Update-<ver>.exe (AppOnly) — same AppId, no AI models, upgrades the program in place.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #error StageDir must be defined (the folder with ClipFactory.exe, python, backend, ffmpeg, ui)
#endif
#ifndef OutDir
  #define OutDir "."
#endif
#define AppName "Clip Factory"
#define AppExe "ClipFactory.exe"

[Setup]
; Never change this GUID: it is how updates find the existing installation.
AppId={{6B1D2F4A-3C58-4E0B-9A7D-C1F0E5B84D27}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Clip Factory
VersionInfoVersion={#AppVersion}
VersionInfoProductName={#AppName}
VersionInfoDescription={#AppName} Setup
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayName={#AppName}
UninstallDisplayIcon={app}\{#AppExe}
SetupIconFile={#SourcePath}\..\..\desktop\assets\icon.ico
WizardImageFile={#SourcePath}\wizard.bmp
WizardSmallImageFile={#SourcePath}\wizard-small.bmp
WizardStyle=modern
InfoBeforeFile={#SourcePath}\before-install.txt
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Per-user by default: no admin prompt, and silent updates work without elevation. The user can still choose "all users" in the dialog.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog commandline
CloseApplications=yes
RestartApplications=no
SetupLogging=yes
ShowLanguageDialog=no
SolidCompression=no
Compression=lzma2/fast
LZMANumBlockThreads=4
OutputDir={#OutDir}
#ifdef AppOnly
OutputBaseFilename=ClipFactory-Update-{#AppVersion}
#else
OutputBaseFilename=ClipFactory-Setup
; Multi-part installer: parts stay below GitHub's 2 GiB release-asset limit and the installer works on any file system.
DiskSpanning=yes
DiskSliceSize=2100000000
SlicesPerDisk=1
#endif

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
#ifndef AppOnly
; The AI models are already compressed; storing them as-is makes building and installing much faster.
Source: "{#ModelsDir}\*"; DestDir: "{app}\models"; Flags: ignoreversion recursesubdirs createallsubdirs nocompression
#endif

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Start {#AppName}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Stops the app and, with /T, everything it started (the Python engine and the AI server) so no file is left locked.
Filename: "{sys}\taskkill.exe"; Parameters: "/IM {#AppExe} /T /F"; Flags: runhidden; RunOnceId: "StopClipFactory"

[Code]
function HasParam(const Name: string): Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), Name) = 0 then begin Result := True; Exit; end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var Purge: Boolean;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    { Projects, campaigns and exports live in %APPDATA%\ClipFactory. They are kept unless the user asks otherwise. }
    Purge := HasParam('/PURGEDATA');
    if (not Purge) and (not UninstallSilent) then
      Purge := MsgBox('Also delete your campaigns, projects, clips and settings?' + #13#10 + #13#10 +
                      'Choose No to keep them (recommended if you plan to reinstall).',
                      mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES;
    if Purge then DelTree(ExpandConstant('{userappdata}\ClipFactory'), True, True, True);
  end;
end;
