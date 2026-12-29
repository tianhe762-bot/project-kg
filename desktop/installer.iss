; Project-KG Windows 安装与卸载向导（Inno Setup 6）
; 特点：
; - 默认安装至当前用户目录 {localappdata}\Programs\Project-KG（免管理员 UAC 弹窗）
; - 允许用户自由选择任意盘符/目录
; - 自动创建桌面与开始菜单快捷方式、注册 Windows 应用卸载项与目录内 unins000.exe
; - 卸载时询问是否同时删除本地知识库数据（%LOCALAPPDATA%\Project-KG），默认保留防误删

#define MyAppName "Project-KG"
#define MyAppPublisher "Project-KG Open Source"
#define MyAppURL "https://github.com/tianhe762-bot/project-kg"
#define MyAppExeName "Project-KG.exe"
#ifndef MyAppVersion
  #define MyAppVersion "3.2.0"
#endif

[Setup]
AppId={{8F6E3D74-2A1B-4C9E-9D5B-7E4A1C2B3F90}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
DefaultDirName={localappdata}\Programs\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
DisableDirPage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\release-setup
OutputBaseFilename=Project-KG-Setup-x64
SetupIconFile=icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
AppMutex=ProjectKG_SingleInstance
CloseApplications=force
RestartApplications=no

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Additional icons:"; Flags: checkedonce

[Files]
Source: "..\dist\Project-KG\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\Uninstall {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName} now"; Flags: nowait postinstall skipifsilent

[Code]
procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  DataDir: String;
begin
  if CurUninstallStep = usPostUninstall then
  begin
    DataDir := ExpandConstant('{localappdata}\Project-KG');
    if DirExists(DataDir) then
    begin
      if MsgBox(
        'Do you also want to remove your local knowledge graph data and backups?' + #13#10 +
        'Path: ' + DataDir + #13#10#13#10 +
        '(Choose No to keep your kg.db for future reinstall)',
        mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
      begin
        DelTree(DataDir, True, True, True);
      end;
    end;
  end;
end;
