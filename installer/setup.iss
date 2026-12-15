#define AppName "Thue dien tu"
#define AppVer GetEnv("APP_VERSION")
#if AppVer == ""
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{6A1C9E52-3B7F-4C1E-9D8A-7A1F2B3C4D5E}
AppName={#AppName}
AppVersion={#AppVer}
AppPublisher=ThueDienTu
DefaultDirName={autopf}\ThueDienTu
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=ThueDienTu-Setup-{#AppVer}
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\ThueDienTu.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng ngoài màn hình (Desktop)"; GroupDescription: "Tùy chọn:"

[Files]
Source: "..\dist\ThueDienTu\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\ThueDienTu.exe"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\ThueDienTu.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ThueDienTu.exe"; Description: "Mở Thuế điện tử ngay"; Flags: nowait postinstall skipifsilent
; Khi cập nhật tự động (cài im lặng) -> tự mở lại ứng dụng
Filename: "{app}\ThueDienTu.exe"; Flags: nowait; Check: IsUpdate

[Code]
function IsUpdate: Boolean;
var i: Integer;
begin
  Result := False;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/UPDATE') = 0 then Result := True;
end;
