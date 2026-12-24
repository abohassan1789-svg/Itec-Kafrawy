"""مسح كل الحركات قبل نقل الأكسس من جديد (الأساسيات بتفضل) — التفاصيل في ``movement_reset_service``.

التشغيل (من فولدر المشروع):
    py -3.11 -m app.tools.reset_movements --db <القاعدة>                             يعرض بس
    py -3.11 -m app.tools.reset_movements --db <القاعدة> --apply [--backup <ملف>]    يمسح

``--db`` إجباري. قاعدة الشغل نفسها لازم معاها ``--backup`` (نسخة pg_dump -Fc منها من نفس اليوم).
``--drop-trial`` = امسح كمان العملاء والموردين ومهندسين المبيعات اللي اتضافوا من البرنامج (من غيره بيفضلوا).
``--drop-account <كود>`` = امسح حساب تجريبي من الدليل (يتكرر لأكتر من حساب).
"""

from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

from app.database.db import Database, get_db
from app.security.session import SESSION
from app.services.errors import BusinessError
from app.services.movement_reset_service import MovementResetService
from app.tools.import_access import start_admin_session


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="reset_movements", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--db", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--drop-trial", action="store_true")
    parser.add_argument("--drop-account", action="append", metavar="CODE")
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    db = Database(replace(get_db().settings, db_name=args.db))
    start_admin_session(db)
    try:
        service = MovementResetService(db)
        view = service.reset(args.backup, args.drop_trial, args.drop_account) if args.apply else service.preview()
    except BusinessError as exc:
        print("وقف:", exc)
        return 1
    finally:
        SESSION.clear()
        db.close()
    print(f"القاعدة: {args.db} — " + ("اتمسحت ✅" if args.apply else "عرض بس (مفيش حاجة اتغيّرت)"))
    for title, rows in (("بيفضل", view["keep"]), ("بيتمسح", view["wipe"])):
        print(f"\n{title}: {sum(rows.values()):,} سطر في {sum(1 for n in rows.values() if n)} جدول")
        for table, n in rows.items():
            if n:
                print(f"  {n:>8,}  {table}")
    print("\nسنين مقفولة بتتفتح:", " · ".join(view["closed_years"]) or "مفيش")
    print("⚠ بيتمسح ومش في الأكسس (مش هيرجع مع النقل):",
          " · ".join(f"{name} {n}" for name, n in view["local"].items()) or "مفيش")
    print("عملاء وموردين ومهندسين مش في الأكسس", "(بيتمسحوا):" if args.drop_trial else "(بيفضلوا — --drop-trial يمسحهم):",
          " · ".join(view["parties"]) or "مفيش")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
