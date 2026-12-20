$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent $PSScriptRoot)
$compiler = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
if (!$compiler) { throw 'Install Inno Setup 6 including Languages\Arabic.isl.' }
py -3.11 -X utf8 -m PyInstaller --noconfirm packaging_win/ITEC.spec
if ($LASTEXITCODE) { throw 'PyInstaller failed' }
$bundle = 'dist\ITEC'
# Keep the client tools separate from the DLLs loaded by Python and Qt.
$pg = Join-Path $env:ProgramFiles 'PostgreSQL\18'
$tools = Join-Path $bundle '_internal\pgtools'
New-Item -ItemType Directory -Path $tools -Force | Out-Null
foreach ($name in @('pg_dump.exe','libpq.dll','libintl-9.dll','liblz4.dll','libzstd.dll',
                     'libcrypto-3-x64.dll','libssl-3-x64.dll','libwinpthread-1.dll','libiconv-2.dll')) {
    Copy-Item -LiteralPath (Join-Path "$pg\bin" $name) -Destination $tools
}
Copy-Item -LiteralPath "$bundle\_internal\VCRUNTIME140.dll" -Destination $tools
Copy-Item -LiteralPath "$pg\server_license.txt","$pg\commandlinetools_3rd_party_licenses.txt" -Destination $tools
& "$tools\pg_dump.exe" --version
if ($LASTEXITCODE) { throw 'Bundled pg_dump failed' }
$files = Get-ChildItem -LiteralPath $bundle -Recurse -File
if ($files | Where-Object { $_.Name -in @('connection.json','.env') -or $_.Extension -in @('.accdb','.mdb','.log','.py','.partial','.sqlite3','.dump') }) {
    throw 'Unexpected data or development files in bundle'
}
if ($files | Where-Object { $_.Extension -eq '.sql' -and $_.Directory.Name -ne 'migrations' }) {
    throw 'Unexpected SQL file outside migration directory'
}
if (!(Test-Path "$bundle\_internal\app\assets\home\company_logo.png")) { throw 'Missing logo' }
$version = (Get-Item "$bundle\ITEC.exe").VersionInfo.ProductVersion
& $compiler /Q packaging_win\ITEC.iss
if ($LASTEXITCODE) { throw 'ISCC failed' }
Get-FileHash -LiteralPath "dist\ITEC-Setup-$version.exe" -Algorithm SHA256
