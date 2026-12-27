#if Product == "CodexBridge"
#define Bridge
#define Label "Codex 随行桥接器"
#else
#define Label "Codex 随行"
#endif
[Setup]
AppId=example.com.{#Product}
AppName={#Label}
#ifdef Bridge
AppVersion=3.0.1
OutputBaseFilename={#Product}-3.0.1
#else
AppVersion=3.0.14
OutputBaseFilename={#Product}-3.0.14
SetupIconFile=client.ico
#endif
DefaultDirName=D:\ruanjian5\{#Product}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallFilesDir={app}\uninstall
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
#ifdef Bridge
UninstallDisplayIcon={app}\runtime\pythonw.exe
#else
UninstallDisplayIcon={app}\CodexSuiXing.exe
#endif
[Files]
Source: "{#Stage}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Dirs]
Name: "{app}\data"
Name: "{app}\cache"
Name: "{app}\logs"
Name: "{app}\updates"
#ifdef Bridge
[Tasks]
Name: "autorun"; Description: "登录 Windows 时启动 Codex 桥接器"; Flags: unchecked
[Icons]
Name: "{userprograms}\Codex 随行桥接器"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\bridge.py"""; WorkingDir: "{app}"
Name: "{userstartup}\Codex 随行桥接器"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\bridge.py"""; WorkingDir: "{app}"; Tasks: autorun
[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-B ""{app}\bridge.py"""; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent; Description: "启动并配对"
#else
[Icons]
Name: "{userdesktop}\Codex 随行"; Filename: "{app}\CodexSuiXing.exe"; WorkingDir: "{app}"; IconFilename: "{app}\resources\app\client.ico"; AppUserModelID: "space.example.CodexSuiXing"
Name: "{userprograms}\Codex 随行"; Filename: "{app}\CodexSuiXing.exe"; WorkingDir: "{app}"; IconFilename: "{app}\resources\app\client.ico"; AppUserModelID: "space.example.CodexSuiXing"
[Run]
Filename: "{app}\CodexSuiXing.exe"; WorkingDir: "{app}"; Flags: postinstall nowait skipifsilent
Filename: "{app}\CodexSuiXing.exe"; WorkingDir: "{app}"; Flags: nowait; Check: ShouldLaunch
[Code]
function ShouldLaunch: Boolean;
begin
  Result := ExpandConstant('{param:LAUNCH|0}') = '1';
end;
#endif
