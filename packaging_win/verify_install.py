"""Windows integration check. Run from the repository with an installed executable as argument."""
import ctypes
import filecmp
from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter, sleep
from uuid import uuid4

import win32api
import win32event
import win32con as wc
import win32gui as gui
import win32process
import win32service
import win32ui
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import APP_VERSION
from app.config import connection_config as cc
from app.services.backup_service import BackupService, pg_environment, pg_tool
from app.config.settings import get_settings
from app.database.db import Database
from app.database import migrator
from app.services.auth_service import DEFAULT_ADMIN_PASSWORD, DEFAULT_ADMIN_USERNAME
from tests.conftest import _create, _drop

ctypes.windll.user32.SetProcessDPIAware()
OUT = ROOT / "build" / "verification"
OUT.mkdir(parents=True, exist_ok=True)


def screenshot(hwnd, name):
    x, y, r, b = gui.GetWindowRect(hwnd)
    w, h = r-x, b-y
    src = gui.GetWindowDC(hwnd)
    dc = win32ui.CreateDCFromHandle(src)
    mem = dc.CreateCompatibleDC()
    bitmap = win32ui.CreateBitmap()
    bitmap.CreateCompatibleBitmap(dc, w, h)
    mem.SelectObject(bitmap)
    try:
        assert ctypes.windll.user32.PrintWindow(int(hwnd), mem.GetSafeHdc(), 2)
        img = Image.frombuffer("RGB", (w, h), bitmap.GetBitmapBits(True), "raw", "BGRX", 0, 1)
        img.save(OUT / (name+".png"))
    finally:
        mem.DeleteDC()
        dc.DeleteDC()
        gui.ReleaseDC(hwnd, src)
        gui.DeleteObject(bitmap.GetHandle())


def launch(exe, env, name, expected="تسجيل الدخول", login=False, alert=""):
    desktop_name = "ITEC_Test_" + uuid4().hex
    desk = win32service.CreateDesktop(desktop_name, 0, 0x000F01FF, None)
    si = win32process.STARTUPINFO()
    si.lpDesktop = "WinSta0\\" + desktop_name
    start = perf_counter()
    proc, thread, pid, _ = win32process.CreateProcess(str(exe), None, None, None, False,
        wc.CREATE_UNICODE_ENVIRONMENT, env, str(exe.parent), si)
    thread.Close()

    def wait_title(title):
        until = perf_counter()+45
        while win32process.GetExitCodeProcess(proc) == 259 and perf_counter() < until:
            try:
                handles = desk.EnumDesktopWindows()
            except win32service.error:
                handles = []
            if not handles:
                gui.EnumWindows(lambda h, _: handles.append(h) if win32process.GetWindowThreadProcessId(h)[1] == pid else None, None)
            for h in handles:
                if not gui.IsWindowVisible(h) or win32process.GetWindowThreadProcessId(h)[1] != pid:
                    continue
                text = gui.GetWindowText(h)
                if title in text:
                    return int(h)
                if "Failed" in text or "تنبيه قاعدة" in text or "Unhandled" in text:
                    screenshot(h, "error")
                    raise RuntimeError(text)
            sleep(.08)
        raise RuntimeError(f"Window {title} not reached. Process status {win32process.GetExitCodeProcess(proc)}")

    try:
        h = wait_title(expected)
        print(name, "seconds", round(perf_counter()-start, 3), flush=True)
        sleep(.45)
        screenshot(h, name)
        if login:
            for value in (DEFAULT_ADMIN_USERNAME, DEFAULT_ADMIN_PASSWORD):
                for char in value:
                    gui.PostMessage(h, wc.WM_CHAR, ord(char), 1)
                sleep(.1)
                gui.PostMessage(h, wc.WM_KEYDOWN, wc.VK_RETURN, 0x1C0001)
                gui.PostMessage(h, wc.WM_KEYUP, wc.VK_RETURN, 0xC01C0001)
                sleep(.4)
            if alert:                              # the default administrator password is still in use
                box = wait_title(alert)
                screenshot(box, "alert")
                gui.PostMessage(box, wc.WM_CLOSE, 0, 0)
            main = wait_title("برنامج الحسابات")
            sleep(1)
            screenshot(main, "home")
            counters = (ctypes.c_size_t * 12)()
            size = ctypes.sizeof(counters)
            counters[0] = size
            if ctypes.windll.psapi.GetProcessMemoryInfo(int(proc), ctypes.byref(counters), size):
                print("home working set MiB", round(counters[2] / 1048576, 1), flush=True)
            print("authenticated home", round(perf_counter()-start, 3), flush=True)
        else:
            gui.PostMessage(h, wc.WM_CLOSE, 0, 0)
            win32event.WaitForSingleObject(proc, 10000)
    finally:
        if win32process.GetExitCodeProcess(proc) == 259:
            win32api.TerminateProcess(proc, 0)
            win32event.WaitForSingleObject(proc, 10000)
        proc.Close()
        desk.CloseDesktop()


def check_upgrade(exe, setup, env, db, before, config, original, logo):
    # Only upgrade our own isolated install, never an existing customer installation.
    if exe.parent != ROOT / "build/sandbox-install" or setup != ROOT / f"dist/ITEC-Setup-{APP_VERSION}.exe":
        raise ValueError("Unexpected sandbox or installer path")
    args = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NOICONS", "/MERGETASKS=!desktopicon",
            "/NORESTART", "/NOCLOSEAPPLICATIONS", "/DIR="+str(exe.parent)]
    history = migrator.applied(db)
    previous_files = set((config.parent / "exports").glob("*.sql"))
    subprocess.run([setup, *args], check=True, timeout=180)
    assert (exe.parent / "_internal/pgtools/pg_dump.exe").is_file()
    version = win32api.GetFileVersionInfo(str(exe), chr(92))
    major, minor, patch = map(int, APP_VERSION.split("."))
    assert version["FileVersionMS"] == (major << 16) | minor
    assert version["FileVersionLS"] == patch << 16
    bundle = ROOT / "dist" / "ITEC"
    for item in bundle.rglob("*"):
        if item.is_file():
            installed = exe.parent / item.relative_to(bundle)
            assert filecmp.cmp(item, installed, shallow=False), item.relative_to(bundle)
    print("PASS installed files match the current build", flush=True)

    def row(source=db):
        # Columns added by the upgrade are ignored, every older value must survive.
        found = source.fetch_one("SELECT * FROM party.customers WHERE code='987'")
        return {k: found[k] for k in before}

    target = {m.version: m.checksum for m in migrator.discover()}
    assert history.items() <= target.items()
    # Force the installed program to use only the bundled client tools.
    env["ProgramFiles"] = str(config.parent)
    launch(exe, env, "updated", login=True, alert="تنبيه أمان للمدير")
    assert row() == before and config.read_bytes() == original
    assert db.fetch_value("SELECT logo FROM core.company_settings") == logo
    assert migrator.applied(db) == target
    print("PASS database scripts", len(history), "->", len(target), flush=True)
    files = {f.name.split("_")[2]: f for f in set((config.parent / "exports").glob("*.sql")) - previous_files}
    # The copy taken before the scripts holds the old structure, the startup copy holds the new one.
    expected = {"startup": target} | ({"upgrade": history} if history != target else {})
    assert files.keys() == expected.keys(), files
    assert db.fetch_value("SELECT count(*) FROM sec.permissions WHERE permission_code LIKE 'sys.backup.%'") == 4
    for kind, versions in expected.items():
        restore_name = "itec_test_restore_" + uuid4().hex[:12]
        dest = Database(replace(db.settings, db_name=restore_name))
        _create(db.settings, restore_name)
        try:
            subprocess.run([pg_tool("psql"), "-X", "-w", "-P", "pager=off", "-v", "ON_ERROR_STOP=1",
                            "--single-transaction", "-f", str(files[kind])], env=pg_environment(dest.settings),
                           check=True, stdout=subprocess.DEVNULL, timeout=120)
            assert row(dest) == before
            assert dest.fetch_value("SELECT logo FROM core.company_settings") == logo
            assert migrator.applied(dest) == versions
            print("PASS restore of the", kind, "copy", flush=True)
        finally:
            dest.close()
            _drop(db.settings, restore_name)
    print(f"PASS upgrade to {APP_VERSION}, profile, customer, logo, backup permissions and bundled dump", flush=True)
    subprocess.run([exe.parent / "unins000.exe", "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART"],
                   check=True, timeout=120)
    assert row() == before and config.read_bytes() == original and not exe.exists() and all(f.is_file() for f in files.values())
    print("PASS uninstall leaves the database and external profile intact", flush=True)


def main(exe):
    settings = get_settings()
    name = "itec_test_setup_" + uuid4().hex[:12]
    assert settings.db_name != name
    db = Database(replace(settings, db_name=name))
    _create(settings, name)
    try:
        with TemporaryDirectory() as temp:
            work = Path(temp)
            config = work / "connection.json"
            env = dict(os.environ, ITEC_CONFIG_PATH=str(config), LOCALAPPDATA=str(work), DB_NAME=name,
                       ProgramData=str(work), PATH=os.environ["SystemRoot"]+r"\System32")
            env.pop("QT_QPA_PLATFORM", None)
            env.pop("PYTHONPATH", None)
            launch(exe, env, "connection", "إعداد الاتصال")
            cc.save(replace(db.settings, db_host="127.0.0.1", db_port=1, db_password="").profile(), config)
            launch(exe, env, "offline", "إعداد الاتصال")
            cc.save(db.settings.profile(), config)
            original = config.read_bytes()
            assert json.loads(original)["database"]["password"].startswith("dpapi:")
            try:
                if exe.parent == ROOT / "build/sandbox-install":
                    file = exe.parent / "_internal/app/database/migrations/0073_income_tax_role.sql"
                    hidden = file.with_suffix(".hold")
                    file.rename(hidden)
                    try:
                        launch(exe, env, "missing_script", "تنبيه قاعدة البيانات")
                        assert db.fetch_value("SELECT count(*) FROM core.schema_migrations") == 0
                    finally:
                        hidden.rename(file)
                launch(exe, env, "first")
                shipped = exe.parent / "_internal/app/database/migrations"
                assert migrator.current_version(db) == len(migrator.discover(shipped))
                assert db.fetch_value("SELECT logo FROM core.company_settings") == (ROOT/"app/assets/home/company_logo.png").read_bytes()
                custom = (ROOT / "app/assets/home/company_logo.png").read_bytes()
                from io import BytesIO
                buf = BytesIO()
                Image.open(BytesIO(custom)).convert("RGB").save(buf, "JPEG")
                db.execute("UPDATE core.company_settings SET logo=%s, logo_mime='image/jpeg', name_ar='شركة تجريبية'", [buf.getvalue()])
                db.execute("INSERT INTO party.customers(code,name_ar,group_id,currency_code) SELECT '987', 'عميل الاختبار', id, 'EGP' FROM party.customer_groups WHERE is_system ORDER BY id LIMIT 1")
                before = db.fetch_one("SELECT * FROM party.customers WHERE code='987'")
                assert before
                launch(exe, env, "restart")
                assert db.fetch_one("SELECT * FROM party.customers WHERE code='987'") == before
                assert db.fetch_value("SELECT logo FROM core.company_settings") == buf.getvalue()
                assert config.read_bytes() == original
                print("PASS first boot, unchanged customer, logo, settings", flush=True)
                folder = work / "exports"
                folder.mkdir()
                backups = BackupService(db, work / "ITEC")
                backups.repository.set_folder(str(folder), 20)
                launch(exe, env, "login", login=True)
                if len(sys.argv) == 3:
                    check_upgrade(exe, Path(sys.argv[2]).resolve(strict=True), env, db, before, config, original,
                                  buf.getvalue())
            finally:
                for f in work.rglob("app.log"):
                    shutil.copyfile(f, ROOT / "build" / "qa.log")
    finally:
        db.close()
        _drop(settings, name)


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True))
