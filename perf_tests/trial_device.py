"""جهاز وهمي واحد = بروسيس لوحده بملف اتصاله ومستخدمه (بيشغّله ``trial_server.py``).

بياخد أوامر JSON من stdin (سطر لكل أمر) ويرد بسطر JSON. كل الشغل بخدمات البرنامج نفسها وبمسار فتح البرنامج نفسه،
ومن غير ``common``: ملف الاتصال (``ITEC_CONFIG_PATH``) هو اللي بيشاور على السيرفر التجريبي.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import random
import sys
import time
from importlib import import_module
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import psycopg  # noqa: E402

from app.config.db_errors import describe_db_error  # noqa: E402
from app.config.settings import get_settings  # noqa: E402
from app.database import db as db_module  # noqa: E402
from app.services.errors import BusinessError  # noqa: E402

DAY = dt.date(2026, 12, 16)
MONTH = (dt.date(2026, 11, 1), dt.date(2026, 12, 31))
db: db_module.Database
services: dict[str, object] = {}


def service(path: str):                               # noqa: ANN201
    """الـ service من «ملف:كلاس[:نوع]» مرة واحدة في الجهاز."""
    if path not in services:
        module, cls, *kind = path.split(":")
        services[path] = getattr(import_module(f"app.services.{module}"), cls)(*kind, db)
    return services[path]


def timed(name: str, fn) -> dict:                     # noqa: ANN001
    """نتيجة خطوة واحدة: وقتها، ولو فشلت الرسالة اللي المستخدم هيشوفها."""
    start = time.time()
    out = {"op": name, "at": start}
    try:
        out["value"] = fn()
    except (BusinessError, psycopg.Error) as exc:
        lost = isinstance(exc, psycopg.OperationalError) and not isinstance(exc, psycopg.errors.LockNotAvailable)
        out.update(error=type(exc).__name__, lost=lost, state=getattr(exc, "sqlstate", None),
                   message=describe_db_error(exc) if isinstance(exc, psycopg.Error) else str(exc))
    out["ms"] = (time.time() - start) * 1000
    return out


def fix(data: dict) -> dict:
    """التواريخ راجعة من JSON نص."""
    return {k: dt.date.fromisoformat(v) if v and k.endswith("_date") else v for k, v in data.items()}


def save(j: dict) -> dict:
    """حفظ وترحيل مستند. ``token`` في البيان، فالمستند يتلاقى حتى لو الجهاز ماعرفش إنه اتحفظ."""
    data = fix(j["data"])
    out = timed(j["kind"], lambda: service(j["service"]).save_draft(
        j.get("id"), data, expected_version=j.get("version"), post=j.get("post", True)))
    out.update(kind=j["kind"], token=j.get("token"), id=out.pop("value", None))
    return out


def reads(ctx: dict, rng: random.Random):             # noqa: ANN201
    """القوايم والتقارير اللي بتتفتح في يوم شغل عادي."""
    return {
        "قايمة الفواتير": lambda: len(service("sales_invoice_service:SalesInvoiceService").list_invoices(*MONTH)),
        "بحث الأصناف": lambda: len(service("item_service:ItemService").lookup_items()),
        "كشف حساب عميل": lambda: len(service("customer_statement_service:CustomerStatementService").statement(
            rng.choice(ctx["customers"]), dt.date(2026, 1, 1), MONTH[1])["rows"]),
        "ملخص اليوم": lambda: bool(service("daily_summary_service:DailySummaryService").summary(DAY)),
        "تقرير المبيعات": lambda: bool(service("sales_report_service:SalesReportService").report(*MONTH)),
        "ميزان المراجعة": lambda: bool(service("trial_balance_service:TrialBalanceService").trial_balance(
            dt.date(2026, 1, 1), MONTH[1])),
        "حركة صنف": lambda: bool(service("item_movement_service:ItemMovementService").report(
            dt.date(2026, 1, 1), MONTH[1], item_id=rng.choice(ctx["items"]))),
        "تقييم المخزون": lambda: bool(service("stock_valuation_service:StockValuationService").report(DAY)),
    }


def do_open(cmd: dict) -> dict:
    """زي ``app/main.py``: فحص حساب التشغيل وإصدار القاعدة، وبعدها دخول المستخدم."""
    from app.services.auth_service import AuthService
    from app.services.startup_service import prepare_database

    def run() -> dict:
        start = time.perf_counter()
        ready = prepare_database(db)
        checked = time.perf_counter()
        if not ready.ok:
            return {"ok": False, "message": ready.message}
        got = AuthService(db).login(cmd["user"], cmd["password"])
        return {"ok": got.ok, "message": got.message, "check_ms": (checked - start) * 1000,
                "login_ms": (time.perf_counter() - checked) * 1000}
    return timed("فتح ودخول", run)


def do_mix(cmd: dict) -> list[dict]:
    """شغل مختلط لحد ``until`` أو لحد ما المستندات تخلص. ``pause`` = وقفة المستخدم بين عمليتين (من، لحد)."""
    rng, out = random.Random(cmd["seed"]), []
    menu = reads(cmd["ctx"], rng) if cmd.get("read_share") else {}
    jobs = iter(cmd["jobs"])
    while time.time() < cmd["until"]:
        if menu and rng.random() < cmd["read_share"]:
            name = rng.choice(list(menu))
            got = timed(name, menu[name])
            got.pop("value", None)
            out.append(got)
        else:
            job = next(jobs, None)
            if job is None:
                break
            got = save(job)
            out.append(got)
            if got.get("id") and (back := job.get("then_return")):
                out.append(give_back(job, got["id"], back))
        if out[-1].get("lost"):
            time.sleep(0.5)                           # المستخدم قرا الرسالة وجرّب تاني
        if cmd.get("pause"):
            time.sleep(rng.uniform(*cmd["pause"]))
    return out


def give_back(job: dict, invoice: int, back: dict) -> dict:
    """مرتجع حتة من أول صنف في الفاتورة اللي لسه متسجلة."""
    source = service(job["service"]).get_invoice(invoice)
    data = {**back["data"], "lines": [{"source_line_id": source["lines"][0]["id"], "qty": "1"}]}
    return save({**back, "data": data})


def do_edit(cmd: dict) -> dict:
    """تعديل نفس المسودة: الشاشة فتحتها على ``version``."""
    return save(cmd["job"])


def do_ui(cmd: dict) -> list:
    """البرنامج الحقيقي بواجهته (من غير ما يظهر على الشاشة): دخول وفتح شاشات، والسيرفر بيعمل ريستارت في النص."""
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication

    from app.services.auth_service import AuthService
    from app.ui.common import messages
    from app.ui.common.theme import apply_app_theme
    from app.ui.main_window import MainWindow, year_closing_alert
    qt = QApplication.instance() or QApplication([])
    apply_app_theme(qt)
    out = []
    if "window" not in services:
        services["window"] = MainWindow(AuthService(db), alert_provider=year_closing_alert)
        services["window"].resize(1366, 768)
        services["window"].show()
    window, shown = services["window"], []
    messages.show_error = lambda _parent, _title, exc: shown.append(messages.error_text(exc))      # بدل شباك بيستنى «موافق»
    for target in cmd["targets"]:
        def go(target=target) -> str:                 # noqa: ANN001
            screen = window.open_screen(target)
            end = time.time() + 2
            while time.time() < end:
                qt.processEvents()
                time.sleep(0.01)
            return type(screen).__name__
        shown.clear()
        out.append({**timed(target, go), "shown": list(shown)})
    if cmd.get("shot"):
        window.open_windows[cmd["targets"][0]].grab().save(cmd["shot"])
    for screen in list(window.open_windows.values()):                # المرة الجاية تتفتح من جديد وتقرا من السيرفر
        screen.close()
    qt.sendPostedEvents(None, QEvent.DeferredDelete)
    qt.processEvents()
    return out


def main() -> None:
    global db
    settings = get_settings()
    if settings.db_port == 5432 or settings.db_name != "erp_perf_trial" or not os.environ.get("ITEC_CONFIG_PATH"):
        sys.exit("وقف: ملف الاتصال مش بتاع السيرفر التجريبي.")
    db = db_module._default = db_module.Database(settings)
    print("ready", flush=True)
    for line in sys.stdin:
        cmd = json.loads(line)
        time.sleep(max(0.0, cmd.get("at", 0) - time.time()))         # كل الأجهزة في نفس اللحظة
        try:
            answer = {"open": do_open, "mix": do_mix, "edit": do_edit, "ui": do_ui,
                      "close": lambda _c: db.close()}[cmd["do"]](cmd)
        except Exception as exc:  # noqa: BLE001 — غلطة في السكريبت نفسه مش في السيرفر
            import traceback
            answer = {"crash": f"{type(exc).__name__}: {exc}", "trace": traceback.format_exc()[-1500:]}
        print(json.dumps(answer, ensure_ascii=False, default=str), flush=True)


if __name__ == "__main__":
    main()
