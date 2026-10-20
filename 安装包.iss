#ifndef BundleDir
  #define BundleDir "dist\WatermarkStudio"
#endif
#ifndef ReleaseDir
  #define ReleaseDir "dist"
#endif
#ifndef AppGuid
  #define AppGuid "{{D7B4CD3B-C441-4DBC-B5CE-B0D02C3C811F}"
#endif
#ifndef ShortcutName
  #define ShortcutName "水印工具"
#endif
[Setup]
AppId={#AppGuid}
AppName=水印工具
AppVersion=2.4.4
VersionInfoVersion=2.4.4.0
VersionInfoProductVersion=2.4.4.0
VersionInfoDescription=水印工具安装程序
AppPublisher=Watermark Studio
DefaultDirName={localappdata}\Programs\WatermarkStudio
DefaultGroupName={#ShortcutName}
DisableProgramGroupPage=yes
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#ReleaseDir}
OutputBaseFilename=水印工具-v2.4.4-安装版
SetupIconFile=assets\watermark.ico
UninstallDisplayIcon={app}\水印工具.ico
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
WizardSizePercent=110
CloseApplications=yes
RestartApplications=no
LicenseFile=LICENSE.txt
InfoBeforeFile=新版使用说明.txt
UninstallDisplayName=水印工具
[Languages]
Name: "chinesesimp"; MessagesFile: "ChineseSimplified.isl"
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："
[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[InstallDelete]
Type: files; Name: "{app}\WatermarkStudio.exe"
[Icons]
Name: "{autoprograms}\{#ShortcutName}\{#ShortcutName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\源码\watermark_gui.py"""; IconFilename: "{app}\水印工具.ico"; WorkingDir: "{app}"
Name: "{autodesktop}\{#ShortcutName}"; Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\源码\watermark_gui.py"""; IconFilename: "{app}\水印工具.ico"; WorkingDir: "{app}"; Tasks: desktopicon
[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: """{app}\源码\watermark_gui.py"""; WorkingDir: "{app}"; Description: "启动水印工具"; Flags: nowait postinstall skipifsilent
