"""سيرفر PostgreSQL تجريبي معزول على نفس الجهاز، و20 جهاز وهمي عليه (التجارب في ``trial_scenarios.py``).

    set ITEC_TRIAL_DIR=<فولدر مؤقت>         # كل حاجة جواه: البيانات وملفات الاتصال والنتايج
    py -3.11 perf_tests/trial_server.py start      # initdb + إعدادات deploy/server + تشغيل على المنفذ 5544 (localhost بس)
    py -3.11 perf_tests/trial_server.py prepare    # القاعدة بمسار فتح البرنامج، وحساب الأجهزة، و20 مستخدم، وبيانات وهمية
    py -3.11 perf_tests/trial_server.py run [اسم التجربة ...]
    py -3.11 perf_tests/trial_server.py drop       # يوقّف السيرفر ويمسح فولدره

الحماية: بيرفض المنفذ 5432، وأي فولدر مش هو اللي عمله (ملف العلامة)، وأي سيرفر ``data_directory`` بتاعه برّه الفولدر.
كلمات السر مولّدة ومتخزنة بـ DPAPI جوه الفولدر، ومابتتطبعش.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
sys.path[:0] = [str(HERE), str(REPO)]

PORT, DB_NAME, STATION = 5544, "erp_perf_trial", "itec_station"
LAN, DEVICES = "127.0.0.64/26", 20                    # «الشبكة الداخلية» الوهمية: الأجهزة 127.0.0.65 .. 84
ROOT = Path(os.environ.get("ITEC_TRIAL_DIR") or Path(tempfile.gettempdir()) / "itec_trial_server").resolve()
DATA, MARK = ROOT / "data", ROOT / "itec_trial_server.marker"
MAINTENANCE = ROOT / "maintenance.json"
BIN = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "PostgreSQL" / "18" / "bin"

if PORT == 5432:
    sys.exit("وقف: 5432 منفذ السيرفر الحقيقي.")


def child_env(config: Path) -> dict[str, str]:
    """بيئة أي بروسيس: ملف اتصاله، ومن غير أي متغيرات PostgreSQL، ولوج البرنامج جوه الفولدر التجريبي."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("PG", "DB_"))}
    return {**env, "ITEC_CONFIG_PATH": str(config), "ITEC_PERF_DB": DB_NAME, "PYTHONUTF8": "1",
            "LOCALAPPDATA": str(ROOT / "appdata")}


def guard() -> None:
    """الفولدر ده إحنا اللي عملناه؟"""
    if not MARK.is_file() or DATA.parent != ROOT:
        sys.exit(f"وقف: {ROOT} مش فولدر السيرفر التجريبي.")


def running() -> bool:
    return subprocess.run([BIN / "pg_ctl", "-D", DATA, "status"], capture_output=True).returncode == 0


def control(action: str, mode: str = "fast") -> float:
    """start / stop / restart على الفولدر التجريبي بس — بيرجع الوقت بالثواني."""
    guard()
    began = time.perf_counter()
    command = [BIN / "pg_ctl", "-D", DATA, "-w", "-t", "60", action]
    if action != "stop":
        command += ["-l", ROOT / "server_start.log"]
    if action != "start":
        command += ["-m", mode]
    subprocess.run(command, check=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   creationflags=subprocess.CREATE_NO_WINDOW)
    return time.perf_counter() - began


def secret(name: str) -> str:
    from app.config import crypto
    return crypto.decrypt(json.loads((ROOT / "secrets.json").read_text())[name])


def write_config(path: Path, user: str, key: str, *, port: int = PORT, db_name: str = DB_NAME, runtime: bool = True) -> Path:
    from app.config import connection_config as cc
    path.parent.mkdir(parents=True, exist_ok=True)
    return cc.save(cc.ConnectionProfile("127.0.0.1", port, db_name, user, secret(key), runtime_only=runtime), path)


def start() -> None:
    if ROOT.exists() and any(ROOT.iterdir()) and not MARK.is_file():
        sys.exit(f"وقف: {ROOT} فيه ملفات مش بتاعتنا.")
    if DATA.exists():
        if not running():
            control("start")
        return print("السيرفر التجريبي شغال", flush=True)
    from app.config import crypto
    ROOT.mkdir(parents=True, exist_ok=True)
    MARK.write_text("itec trial server")
    words = {name: secrets.token_urlsafe(24) for name in
             ("postgres", STATION, *(f"dev{n:02}" for n in range(1, DEVICES + 1)))}
    (ROOT / "secrets.json").write_text(json.dumps({k: crypto.encrypt(v) for k, v in words.items()}))
    pwfile = ROOT / "pw.tmp"
    try:
        pwfile.write_text(words["postgres"])
        subprocess.run([BIN / "initdb", "-D", DATA, "-U", "postgres", "-E", "UTF8", "--auth=scram-sha-256",
                        f"--pwfile={pwfile}"], check=True, stdout=subprocess.DEVNULL)
    finally:
        pwfile.unlink(missing_ok=True)
    shutil.copy(REPO / "deploy/server/itec_server.conf", DATA)
    with (DATA / "postgresql.conf").open("a", encoding="utf-8") as conf:
        conf.write(f"\ninclude 'itec_server.conf'\nlisten_addresses = '127.0.0.1'\nport = {PORT}\n")
    hba = (REPO / "deploy/server/pg_hba.itec.conf").read_text(encoding="utf-8")
    (DATA / "pg_hba.conf").write_text(
        hba.replace("{LAN}", LAN).replace("{DB}", DB_NAME).replace("{STATION}", STATION), encoding="utf-8")
    write_config(MAINTENANCE, "postgres", "postgres", db_name="postgres", runtime=False)
    control("start")
    print(f"السيرفر التجريبي شغال على 127.0.0.1:{PORT} ✅", flush=True)


def drop() -> None:
    guard()
    if running():
        control("stop")
    for _ in range(20):
        shutil.rmtree(ROOT, ignore_errors=True)
        if not ROOT.exists():
            return print("السيرفر التجريبي اتمسح ✅", flush=True)
        time.sleep(0.5)
    sys.exit(f"باقي ملفات في {ROOT}")


# ---- جهاز الصيانة ------------------------------------------------------------
def maintenance_db():                                 # noqa: ANN201
    """القاعدة بحساب الصيانة، بعد التأكد إن السيرفر اللي رد هو التجريبي."""
    import common
    db = common.open_db()
    where = Path(db.fetch_value("SHOW data_directory")).resolve()
    if where != DATA or common.TEST_SETTINGS.db_port != PORT:
        sys.exit(f"وقف: السيرفر المتصل بياناته في {where}.")
    return db


# ---- الأجهزة -------------------------------------------------------------------
class Process:
    """بروسيس بياخد سطر ويرد بسطر."""

    def __init__(self, name: str, args: list, config: Path) -> None:
        self.log = (ROOT / "logs" / f"{name}.log").open("a", encoding="utf-8")
        self.process = subprocess.Popen([sys.executable, *map(str, args)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.log, text=True, encoding="utf-8", env=child_env(config), cwd=REPO,
                                        creationflags=subprocess.CREATE_NO_WINDOW)

    def line(self) -> str:
        got = self.process.stdout.readline().strip()
        if not got:
            raise RuntimeError(f"البروسيس وقف — شوف {self.log.name}")
        return got

    def say(self, text: str) -> str:
        self.process.stdin.write(text + "\n")
        self.process.stdin.flush()
        return self.line()

    def stop(self) -> None:
        self.process.kill()
        self.process.wait()
        self.log.close()


class Device:
    """جهاز وهمي: سلكه (عنوانه وزمن شبكته) وبروسيسه ومستخدمه."""

    def __init__(self, n: int, delay_ms: float = 0.25, source: str | None = None) -> None:
        self.n, self.user = n, f"dev{n:02}"
        (ROOT / "logs").mkdir(exist_ok=True)
        self.wire = Process(f"wire{n:02}", [HERE / "trial_wire.py", PORT, source or f"127.0.0.{64 + n}", delay_ms], MAINTENANCE)
        self.port = int(self.wire.line())
        config = write_config(ROOT / "devices" / self.user / "connection.json", STATION, STATION, port=self.port)
        self.program = Process(self.user, [HERE / "trial_device.py"], config)

    def ready(self) -> "Device":
        self.program.line()
        return self

    def ask(self, do: str, **cmd):                    # noqa: ANN003, ANN201
        answer = json.loads(self.program.say(json.dumps({"do": do, **cmd}, ensure_ascii=False, default=str)))
        if isinstance(answer, dict) and "crash" in answer:
            raise RuntimeError(f"{self.user}: {answer['crash']}\n{answer['trace']}")
        return answer

    def open(self, at: float = 0) -> dict:
        return self.ask("open", user=self.user, password=secret(self.user), at=at)

    def stop(self) -> None:
        self.program.stop()
        self.wire.stop()


class Office:
    """كل الأجهزة. ``each(fn)`` بينادي ``fn(الجهاز)`` على الكل في نفس الوقت."""

    def __init__(self, count: int = DEVICES, delay_ms: float = 0.25) -> None:
        self.pool = ThreadPoolExecutor(count + 4)
        self.devices = [Device(n, delay_ms) for n in range(1, count + 1)]
        self.each(Device.ready)

    def each(self, fn, devices: list[Device] | None = None) -> list:     # noqa: ANN001
        return list(self.pool.map(fn, devices or self.devices))

    def login(self) -> list[dict]:
        at = time.time() + 1
        return self.each(lambda d: d.open(at))

    def stop(self) -> None:
        for d in self.devices:
            d.stop()
        self.pool.shutdown()


def main() -> None:
    action, *names = sys.argv[1:] or [""]
    if action == "start":
        start()
    elif action == "drop":
        drop()
    elif action in ("prepare", "run"):
        guard()
        if not running():
            control("start")
        os.environ.update(child_env(MAINTENANCE))     # قبل أي import من common
        import trial_scenarios
        trial_scenarios.prepare() if action == "prepare" else trial_scenarios.run(names)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
