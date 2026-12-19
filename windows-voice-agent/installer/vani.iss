; Vani installer (Inno Setup). Build:  ISCC.exe installer\vani.iss  ->  dist\VaniSetup.exe
; Installs per user (no admin), sets up Python + packages with uv, adds desktop / Start menu shortcuts
; and starts Vani with Windows. API keys are never bundled: they live in .env on the user's PC.

#define AppName "Vani"
#define AppVersion "0.6.3"

[Setup]
AppId={{7A1D3C55-2B7E-4B7F-9E0C-5A7A1E5C0D11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Vani
DefaultDirName={localappdata}\Programs\Vani
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\dist
OutputBaseFilename=VaniSetup
SetupIconFile=..\assets\vani.ico
UninstallDisplayIcon={app}\assets\vani.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Files]
Source: "..\vani\*.py"; DestDir: "{app}\vani"; Flags: ignoreversion
Source: "..\vani\page_skills\*.js"; DestDir: "{app}\vani\page_skills"; Flags: ignoreversion
Source: "..\assets\vani.ico"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\assets\vani.png"; DestDir: "{app}\assets"; Flags: ignoreversion
Source: "..\chrome-extension\*"; DestDir: "{app}\chrome-extension"; Flags: ignoreversion recursesubdirs
Source: "..\requirements.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\.env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\installer_uv.exe"; DestDir: "{app}\tools"; DestName: "uv.exe"; Flags: ignoreversion
Source: "setup.cmd"; DestDir: "{app}\tools"; Flags: ignoreversion

[Icons]
Name: "{userdesktop}\Vani"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m vani --supervise"; WorkingDir: "{app}"; IconFilename: "{app}\assets\vani.ico"
Name: "{userprograms}\Vani"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m vani --supervise"; WorkingDir: "{app}"; IconFilename: "{app}\assets\vani.ico"
Name: "{userstartup}\Vani"; Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m vani --supervise"; WorkingDir: "{app}"; IconFilename: "{app}\assets\vani.ico"

[Run]
; Python 3.12 + packages (first install downloads them; a few minutes). Log: {app}\setup.log
Filename: "{app}\tools\setup.cmd"; WorkingDir: "{app}"; StatusMsg: "Installing Vani's components (speech, AI, Chrome control)... this takes a few minutes"; Flags: runhidden waituntilterminated
Filename: "{app}\.venv\Scripts\pythonw.exe"; Parameters: "-m vani --supervise"; WorkingDir: "{app}"; Description: "Start Vani now"; Flags: postinstall nowait skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\.venv"
Type: filesandordirs; Name: "{app}\python"
Type: files; Name: "{app}\setup.log"
Type: filesandordirs; Name: "{app}\vani\__pycache__"
