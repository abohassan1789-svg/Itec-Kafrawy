$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$compiler = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (!$compiler) { throw 'Install Inno Setup 6 including Languages\Arabic.isl.' }
py -3.11 -X utf8 -m PyInstaller --noconfirm packaging_win/ITEC.spec
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
$bundle = 'dist\ITEC'
$files = Get-ChildItem -LiteralPath $bundle -Recurse -File
if ($files | Where-Object { $_.Name -in @('connection.json','.env') -or $_.Extension -in @('.accdb','.mdb','.log','.py') }) {
    throw 'Unexpected data or development files in bundle'
}
if (!(Test-Path "$bundle\_internal\app\assets\home\company_logo.png")) { throw 'Missing logo' }
$version = (Get-Item "$bundle\ITEC.exe").VersionInfo.ProductVersion
& $compiler /Q packaging_win\ITEC.iss
if ($LASTEXITCODE) { throw 'ISCC failed' }
Get-FileHash -LiteralPath "dist\ITEC-Setup-$version.exe" -Algorithm SHA256
