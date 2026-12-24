"""نقل بيانات الأكسس للبرنامج — المرحلة 11 (بمراحل صغيرة).

التشغيل (من فولدر المشروع):
    py -3.11 -m app.tools.import_access master "Review1/ITEC6 (25.06.2026).accdb"
    py -3.11 -m app.tools.import_access docs "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]
    py -3.11 -m app.tools.import_access cash "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]
    py -3.11 -m app.tools.import_access expenses "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]
    py -3.11 -m app.tools.import_access cheques "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]
    py -3.11 -m app.tools.import_access stock "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]
    py -3.11 -m app.tools.import_access cashfix "Review1/ITEC6 (25.06.2026).accdb" [--db itec_dryrun]

    py -3.11 -m app.tools.import_access refresh "<الملف الجديد>" --old "<الملف اللي اتنقل قبله>" [--db itec_dryrun]

المراحل:
    refresh  ملف أكسس أحدث: اللي اتعدّل أو اتمسح في الأكسس بين الملفين (أصناف · أطراف · أوامر توريد) — بعد مسح الحركات
    items    الماركات والأصناف الجديدة
    master   العملاء · الموردين · الموظفين · الخزينة · البنوك · أوامر التوريد
    docs     المشتريات · المبيعات · ومرتجعاتهم (بالترتيب الزمني — كل مستند بقيده وحركة مخزونه)
    cash     سندات العملاء والموردين الكاش + الشيكات والتحويلات المدفوعة
    expenses المصروفات (والأنواع اللي اتمسحت من الأكسس بتتعمل) + العهد وتسوياتها
    cheques  الشيكات / التحويلات غير المدفوعة ← شاشة الشيكات (العملاء مسودة / الموردين مصدرة)
    stock    تسويات الجرد (Gard2 بتاريخ 2026-03-24 + فروق 3hoda بتواريخها)
    cashfix  قيد تصحيح للفواتير النقدي اللي إجمالي رأسها في الأكسس ≠ أصنافها (زي كشف الأكسس والخزينة)
    settle   قيود تسوية أرصدة الأطراف زي الأكسس: «تقفيل حساب» السالب في الشراء · البيع من غير نوع دفع
    costdiff قيد «فروق التكلفة» اللي ظهرت من ترتيب النقل (لكل مستند بتاريخه)
    close    إقفال السنين اللي خلصت بالترتيب (2024 ثم 2025)
    all      المراحل من docs لـ close ورا بعض (على قاعدة اتمسحت حركاتها بـ reset_movements)

``--db`` = قاعدة تانية بنفس بيانات الاتصال (تجربة على نسخة قبل DBITEC).

* بيتأكد إن سكريبتات القاعدة اتنفذت (زي فتح البرنامج) وبعدين كل مرحلة في transaction واحد (يا كله يا مفيش).
* لو اتشغّل تاني: اللي اتنقل قبل كده بيتعدّى (``access_id``).
* الشغل بيتسجّل في سجل التعديلات باسم أول مدير نظام نشط (الأداة دي بتشتغل من جهاز السيرفر بصلاحية القاعدة
  نفسها، فمفيش شاشة دخول).
"""

from __future__ import annotations

import sys
from dataclasses import replace

from app.database import migrator
from app.database.db import Database, get_db
from app.security.session import SESSION
from app.services.access_import_cash import (AccessAccountClose, AccessCashFix, AccessCashImport, read_access_cash,
                                             read_access_cash_heads)
from app.services.access_import_cheques import AccessChequesImport, read_access_cheques
from app.services.access_import_docs import AccessDocsImport, read_access_docs
from app.services.access_import_expenses import AccessExpensesImport, read_access_expenses
from app.services.access_import_stock import AccessStockImport, read_access_stock
from app.services.access_import_finish import AccessImportFinish
from app.services.access_import_refresh import AccessRefresh
from app.services.access_import_service import AccessImportService, read_access, read_access_master
from app.repositories.security_repository import AuthorizationReader
from app.services.permission_service import PermissionService

ALL = ("docs", "cash", "expenses", "cheques", "stock", "cashfix", "settle", "costdiff", "close")
STAGES = ("refresh", "items", "master", *ALL, "all")


def start_admin_session(db: Database) -> None:
    """SESSION باسم أول مدير نظام نشط (للصلاحيات وسجل التعديلات)."""
    user = db.fetch_one("SELECT * FROM sec.app_users WHERE is_admin AND is_active ORDER BY id LIMIT 1")
    if user is None:
        raise RuntimeError("مفيش مدير نظام نشط في القاعدة.")
    permissions = PermissionService(db)
    SESSION.start(user, permissions.effective_codes(user),
                  load_authorization=AuthorizationReader(db))


def main(argv: list[str]) -> int:
    options: dict[str, str | None] = {}
    for name in ("--db", "--old"):
        if name in argv:
            i = argv.index(name)
            options[name] = argv[i + 1] if i + 1 < len(argv) else None
            argv = argv[:i] + argv[i + 2:]
            if not options[name]:
                print(__doc__)
                return 2
    db_name, old_path = options.get("--db"), options.get("--old")
    if len(argv) != 2 or argv[0] not in STAGES or (argv[0] == "refresh") != bool(old_path):
        print(__doc__)
        return 2
    stage, path = argv
    db = get_db() if db_name is None else Database(replace(get_db().settings, db_name=db_name))
    print("القاعدة:", db.settings.db_name)
    applied = migrator.migrate(db)
    if applied:
        print("سكريبتات القاعدة اللي اتنفذت:", ", ".join(getattr(m, "name", str(m)) for m in applied))
    start_admin_session(db)
    try:
        for step in ALL if stage == "all" else (stage,):
            print(f"\n== {step}")
            _run(db, step, path, old_path)
    finally:
        SESSION.clear()
    return 0


def _run(db: Database, stage: str, path: str, old_path: str | None = None) -> None:
    if stage == "refresh":
        old, new = ({**read_access(p), **read_access_master(p)} for p in (old_path, path))
        report = AccessRefresh(db).run(old, new)
    elif stage == "items":
        data = read_access(path)
        print(f"في الأكسس: {len(data['brands'])} ماركة · {len(data['shops'])} قسم · {len(data['items'])} صنف")
        report = AccessImportService(db).import_items(data)
    elif stage == "master":
        data = read_access_master(path)
        print(f"في الأكسس: {len(data['customers'])} عميل · {len(data['suppliers'])} مورد · "
              f"{len(data['employees'])} موظف · {len(data['banks'])} بنك · {len(data['projects'])} أمر توريد")
        report = AccessImportService(db).import_master(data)
    elif stage == "docs":
        data = read_access_docs(path)
        print("في الأكسس: " + " · ".join(f"{k} {len(v)}" for k, v in data.items()))
        report = AccessDocsImport(db, progress=lambda m: print("  …", m, flush=True)).run(data)
    elif stage == "cash":
        data = read_access_cash(path)
        print("في الأكسس: " + " · ".join(f"{k} {len(v)}" for k, v in data.items()))
        report = AccessCashImport(db, progress=lambda m: print("  …", m, flush=True)).run(data)
    elif stage == "expenses":
        data = read_access_expenses(path)
        print("في الأكسس: " + " · ".join(f"{k} {len(v)}" for k, v in data.items()))
        report = AccessExpensesImport(db).run(data)
    elif stage == "stock":
        stock = AccessStockImport(db).run(read_access_stock(path))
        for line in stock.lines_text():
            print("•", line)
        return
    elif stage == "costdiff":
        made = AccessImportFinish(db).book_cost_differences()
        print(f"• فروق تكلفة اتقيّدت: {len(made)} مستند (صافي {sum(m['amount'] for m in made):,.2f})")
        return
    elif stage == "close":
        for c in AccessImportFinish(db).close_years():
            print(f"• {c['year_code']}: {c['closing_no']} · صافي الربح {c['net_profit']:,.2f}")
        return
    elif stage == "cashfix":
        report = AccessCashFix(db).run(read_access_cash_heads(path))
    elif stage == "settle":
        report = AccessAccountClose(db).run(read_access_docs(path))
    elif stage == "cheques":
        report = AccessChequesImport(db).run(read_access_cheques(path))
    for line in report.lines():
        print("•", line)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
