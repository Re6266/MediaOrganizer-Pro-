; MediaOrganizer-Pro Windows x64 Inno Setup 6 安装脚本
; 从与免安装 ZIP 完全相同的 staging 目录构建，确保双产物内容一致。

#ifndef AppVersion
  #define AppVersion "0.6.0-beta.1"
#endif

#ifndef StagingDir
  #define StagingDir "..\dist\MediaOrganizer-Pro-" + AppVersion + "-Windows-x64"
#endif

#ifndef OutputDir
  #define OutputDir "..\dist"
#endif

#define AppName "MediaOrganizer-Pro"
#define AppExeName "MediaOrganizer-Pro.exe"
#define AppPublisher "MediaOrganizer-Pro Team"
#define AppURL "https://github.com/Re6266/MediaOrganizer-Pro-"

[Setup]
AppId={{8E3C6B42-4D9E-4B1C-9E6A-2A7E9D5C4F10}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
AllowNoIcons=yes
; 默认按当前用户安装，无需管理员 UAC 权限
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename=MediaOrganizer-Pro-{#AppVersion}-Windows-x64-Setup
SetupIconFile=..\static\assets\app_icon.ico
UninstallDisplayIcon={app}\{#AppExeName}
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=auto

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut (创建桌面快捷方式)"; GroupDescription: "Additional tasks (附加任务):"; Flags: unchecked

[Files]
Source: "{#StagingDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\使用说明 (README)"; Filename: "{app}\README-Windows.txt"
Name: "{group}\卸载 {#AppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "Launch {#AppName} (启动 {#AppName})"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 仅清理安装目录内可能生成的字节码缓存，绝不触碰 %LOCALAPPDATA%\MediaOrganizer-Pro 用户数据目录
Type: filesandordirs; Name: "{app}\app\__pycache__"

[Code]
const
  WebView2Guid = '{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}';
  WebView2DownloadUrl = 'https://go.microsoft.com/fwlink/p/?LinkId=2124703';

function IsWebView2Installed(): Boolean;
var
  Version: String;
begin
  Result := False;
  if RegQueryStringValue(HKLM64, 'SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients\' + WebView2Guid, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;
  if RegQueryStringValue(HKLM64, 'SOFTWARE\Microsoft\EdgeUpdate\Clients\' + WebView2Guid, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;
  if RegQueryStringValue(HKCU, 'Software\Microsoft\EdgeUpdate\Clients\' + WebView2Guid, 'pv', Version) and (Version <> '') and (Version <> '0.0.0.0') then
  begin
    Result := True;
    Exit;
  end;
end;

function InitializeSetup(): Boolean;
var
  ErrorCode: Integer;
  Res: Integer;
begin
  Result := True;
  if (not WizardSilent) and (not IsWebView2Installed()) then
  begin
    Res := MsgBox(
      '未检测到 Microsoft Edge WebView2 Runtime。' + #13#10 + #13#10 +
      'MediaOrganizer-Pro 桌面窗口需要 WebView2 Runtime 才能正常显示。' + #13#10 +
      '点击“是”将打开微软官方 WebView2 下载页面并继续安装；' + #13#10 +
      '点击“否”将直接继续安装（您可稍后自行安装 WebView2）；' + #13#10 +
      '点击“取消”退出安装向导。',
      mbConfirmation, MB_YESNOCANCEL);
    if Res = IDYES then
    begin
      ShellExec('open', WebView2DownloadUrl, '', '', SW_SHOWNORMAL, ewNoWait, ErrorCode);
    end
    else if Res = IDCANCEL then
    begin
      Result := False;
    end;
  end;
end;
