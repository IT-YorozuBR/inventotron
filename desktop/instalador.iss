; Instalador do Inventário Rápido (Inno Setup 6). Gere antes o dist\ com o PyInstaller.
; Compilar: "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" instalador.iss
; Instala só para o usuário atual: não pede administrador.

#define Versao "1.0.0"

[Setup]
AppId={{6F1C2A4E-8B7D-4C1E-9A55-3D2B7E9F1A10}
AppName=Inventário Rápido
AppVersion={#Versao}
AppPublisher=TI
DefaultDirName={autopf}\Inventario Rapido
DefaultGroupName=Inventário Rápido
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename=InventarioRapido-{#Versao}-instalador
SetupIconFile=inventario_rapido\recursos\icone.ico
UninstallDisplayIcon={app}\InventarioRapido.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
ShowLanguageDialog=no

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Files]
Source: "dist\InventarioRapido\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
; Para instalar em várias máquinas já apontando para o servidor, coloque um config.padrao.json
; ao lado deste arquivo (ver README) e ele será copiado junto.
Source: "config.padrao.json"; DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

[Icons]
Name: "{autoprograms}\Inventário Rápido"; Filename: "{app}\InventarioRapido.exe"
Name: "{autodesktop}\Inventário Rápido"; Filename: "{app}\InventarioRapido.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Criar atalho na área de trabalho"; Flags: unchecked

[Registry]
; Removido na desinstalação (o próprio app liga/desliga pelas configurações).
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "InventarioRapido"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\InventarioRapido.exe"; Description: "Abrir o Inventário Rápido"; Flags: nowait postinstall skipifsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/f /im InventarioRapido.exe"; Flags: runhidden; RunOnceId: "Encerrar"
