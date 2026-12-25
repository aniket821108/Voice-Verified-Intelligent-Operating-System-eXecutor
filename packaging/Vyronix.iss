[Setup]
AppId=VYRONIX.LocalAssistant
AppName=VYRONIX
AppVersion=0.2.0
DefaultDirName={localappdata}\Programs\VYRONIX
DefaultGroupName=VYRONIX
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=..\dist
OutputBaseFilename=VYRONIX-Setup
Compression=zip/1
WizardStyle=modern
ExtraDiskSpaceRequired=4500000000
UninstallDisplayIcon={app}\VYRONIX.exe
[Files]
Source: "..\build\launcher\VYRONIX.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\runtime\*"; DestDir: "{app}\runtime"; Excludes: "sitecustomize.py,python313._pth,Lib\*"; Flags: ignoreversion
Source: "sitecustomize.py"; DestDir: "{app}\runtime"; Flags: ignoreversion
Source: "python313._pth"; DestDir: "{app}\runtime"; Flags: ignoreversion
Source: "..\src\vyronix\*.py"; DestDir: "{app}\src\vyronix"; Flags: recursesubdirs ignoreversion
Source: "..\src\vyronix\ui\styles\*.qss"; DestDir: "{app}\src\vyronix\ui\styles"; Flags: ignoreversion
Source: "..\extension\*"; DestDir: "{app}\extension"; Flags: ignoreversion
Source: "..\data\models\*"; DestDir: "{app}\data\models"; Excludes: "*.part"; Flags: recursesubdirs ignoreversion
Source: "..\build\browsers\chromium_headless_shell-1260\*"; DestDir: "{app}\browsers\chromium_headless_shell-1260"; Flags: recursesubdirs ignoreversion
Source: "..\build\libraries.zip"; DestDir: "{tmp}"; Flags: dontcopy nocompression
Source: "..\build\libraries.json"; DestDir: "{tmp}"; Flags: dontcopy
Source: "extract.py"; DestDir: "{tmp}"; Flags: dontcopy
[Icons]
Name: "{group}\VYRONIX"; Filename: "{app}\VYRONIX.exe"; WorkingDir: "{app}"
Name: "{group}\Browser extension folder"; Filename: "{app}\extension"
[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime\Lib\site-packages"
[Code]
procedure CurStepChanged(CurStep: TSetupStep);
var
  ResultCode: Integer;
begin
  if CurStep = ssPostInstall then
  begin
    WizardForm.StatusLabel.Caption := 'Verifying and extracting the offline runtime...';
    ExtractTemporaryFile('libraries.json');
    ExtractTemporaryFile('libraries.zip');
    ExtractTemporaryFile('extract.py');
    if not Exec(ExpandConstant('{app}\runtime\python.exe'),
      ExpandConstant('"{tmp}\extract.py" "{tmp}\libraries.zip"'), ExpandConstant('{app}'),
      SW_HIDE, ewWaitUntilTerminated, ResultCode) or (ResultCode <> 0) then
        RaiseException('Offline runtime extraction failed.');
  end;
end;
