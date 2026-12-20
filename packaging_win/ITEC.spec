from pathlib import Path
import sys
from PyInstaller.utils.win32.versioninfo import VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct

root = Path(SPECPATH).parent
sys.path.insert(0, str(root))
from app import APP_VERSION
from app.database.migrator import discover

version = tuple(map(int, APP_VERSION.split("."))) + (0,)
info = VSVersionInfo(ffi=FixedFileInfo(filevers=version, prodvers=version, fileType=1, OS=0x40004),
    kids=[StringFileInfo([StringTable("040904B0", [
        StringStruct("FileDescription", "ITEC Accounting"), StringStruct("ProductName", "A-H CODE"),
        StringStruct("FileVersion", APP_VERSION), StringStruct("ProductVersion", APP_VERSION),
        StringStruct("OriginalFilename", "ITEC.exe")])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])])])

scripts = discover()
assert [m.version for m in scripts] == list(range(1, len(scripts)+1)) and len(scripts) >= 73
generated = root / "build" / "release_modules"
generated.mkdir(parents=True, exist_ok=True)
manifest = {m.path.name: m.checksum for m in scripts}
(generated / "itec_release.py").write_text("MIGRATIONS = " + repr(manifest), encoding="utf8")
assets = root / "app" / "assets"
icon = assets / "app_icon.ico"
data = [(str(icon), "app/assets"), (str(assets / "home/company_logo.png"), "app/assets/home")]
data += [(str(m.path), "app/database/migrations") for m in scripts]
a = Analysis([str(root / "app/main.py")], pathex=[str(root), str(generated)], datas=data,
             hiddenimports=["psycopg_binary", "itec_release"],
             excludes=["pytest","pyodbc","matplotlib","numpy","pandas","scipy","IPython","tkinter",
                       "PyQt5","PyQt6","PySide2","app.tools","tests","notebook","torch","tensorflow"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="ITEC", console=False, icon=str(icon),
          version=info, upx=False)
coll = COLLECT(exe, a.binaries, a.datas, name="ITEC", upx=False)
