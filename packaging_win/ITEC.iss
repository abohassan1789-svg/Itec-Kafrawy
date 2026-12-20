#define SourceDir "..\dist\ITEC"
#define Version GetStringFileInfo(SourceDir + "\ITEC.exe", "ProductVersion")
[Setup]
AppId={{D44DE0F7-1089-49C9-90C1-C89172ABF036}
AppName=ITEC
AppVersion={#Version}
AppVerName=ITEC {#Version}
AppPublisher=A-H CODE
DefaultDirName={localappdata}\Programs\ITEC
DefaultGroupName=ITEC
DisableProgramGroupPage=yes
DisableDirPage=auto
DisableWelcomePage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=ITEC-Setup-{#Version}
SetupIconFile=..\app\assets\app_icon.ico
UninstallDisplayIcon={app}\ITEC.exe
VersionInfoVersion={#Version}
VersionInfoCompany=A-H CODE
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
UsePreviousTasks=yes
[Languages]
Name: "ar"; MessagesFile: "compiler:Languages\Arabic.isl"
[Messages]
WelcomeLabel1=أهلاً بك في برنامج حسابات آي تيك
WelcomeLabel2=سيتم تثبيت ITEC {#Version} لحسابك على ويندوز.%n%nقبل تحديث أجهزة الشركة، احفظ نسخة احتياطية من قاعدة البيانات وأغلق البرنامج على كل الأجهزة. احتفظ بمسار التثبيت الحالي عند التحديث.%n%nتحديث قاعدة البيانات يتم عند فتح البرنامج بعد التثبيت.
[Tasks]
Name: "desktopicon"; Description: "إنشاء اختصار على سطح المكتب"
[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs
[Icons]
Name: "{group}\ITEC"; Filename: "{app}\ITEC.exe"; AppUserModelID: "AHCODE.ITEC.Accounting"
Name: "{userdesktop}\ITEC Accounting"; Filename: "{app}\ITEC.exe"; Tasks: desktopicon; AppUserModelID: "AHCODE.ITEC.Accounting"
[Run]
Filename: "{app}\ITEC.exe"; Description: "تشغيل البرنامج الآن"; Flags: postinstall nowait skipifsilent unchecked
[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Installed, Incoming: Int64;
begin
  Result := '';
  if GetPackedVersion(ExpandConstant('{app}\ITEC.exe'), Installed) and
     StrToVersion('{#Version}', Incoming) and (ComparePackedVersion(Installed, Incoming) > 0) then
    Result := 'الإصدار المثبت أحدث من هذه النسخة. استخدم إصدارًا أحدث.';
end;
