"""المطابقة بعد نقل الأكسس: رصيد كل (صنف + نوع + تكلفة) قصاد «Q-store»، وأرصدة الأطراف والنقدية والربح قصاد قاعدة قديمة.

    py -3.11 -m app.tools.compare_access_stock "<ملف الأكسس>" --db <القاعدة> [--before <قاعدة قبل النقل>] [--out <كشف.xlsx>]

قراية بس. الشاشة بتطبع أعداد وإجماليات، و``--out`` كشف إكسل **فيه أسماء وأرقام حقيقية ← مايترفعش على GitHub**.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from typing import Any

from app.database.db import Database, get_db
from app.security.session import SESSION
from app.services.access_compare_service import REASONS, AccessCompareService, read_q_store
from app.services.access_import_docs import read_access_docs
from app.services.access_import_stock import read_access_stock
from app.tools.import_access import start_admin_session

KIND = {"invoice": "فاتورة", "statement": "بيان", None: "من غير نوع"}
TYPE = {"customer": "عميل", "supplier": "مورد", "treasury": "خزينة", "bank": "بنك"}
PART = {"revenue": "الإيرادات", "cogs": "تكلفة المبيعات", "other": "باقي المصروفات", "net": "صافي الربح"}


def _reasons(row: dict[str, Any]) -> str:
    return " + ".join(REASONS[r] for r in row["reasons"])


def _profit_rows(books: dict[str, Any], before: dict[str, Any] | None) -> list[list[Any]]:
    rows = []
    for year in sorted({*books["profit"], *(before["profit"] if before else ())}):
        for part, title in PART.items():
            new = books["profit"].get(year, {}).get(part, Decimal(0))
            old = before["profit"].get(year, {}).get(part, Decimal(0)) if before else None
            rows.append([year, title, old, new, None if old is None else new - old])
    return rows


def _workbook(path: Path, result: dict[str, Any], differences: list[dict[str, Any]], profit: list[list[Any]]) -> None:
    from openpyxl import Workbook  # noqa: PLC0415
    from openpyxl.styles import Font, PatternFill  # noqa: PLC0415

    def stock(rows: list[dict[str, Any]]) -> list[list[Any]]:
        return [[r["code"], r["name"], KIND[r["kind"]], r["cost"], r["access"], r["program"], r["diff"], _reasons(r)]
                for r in rows]

    head = ["كود الصنف", "الصنف", "النوع", "سعر التكلفة", "رصيد الأكسس", "رصيد البرنامج", "الفرق", "السبب"]
    sheets = [
        ("الربح", ["السنة", "البند", "قبل", "بعد", "الفرق"], profit),
        ("فروق الأطراف والنقدية", ["النوع", "الكود", "الاسم", "قبل", "بعد", "الفرق"],
         [[TYPE[d["type"]], d["code"], d["name"], d["before"], d["after"], d["diff"]] for d in differences]),
        ("أرصدة سالبة", [*head, "القيمة"], [[*line, r["value"]] for line, r in zip(stock(result["negatives"]),
                                                                                  result["negatives"])]),
        ("فروق رصيد السعر", head, stock(result["different"])),
        ("فروق رصيد الصنف", ["كود الصنف", "الصنف", "رصيد الأكسس", "رصيد البرنامج", "الفرق"],
         [[r["code"], r["name"], r["access"], r["program"], r["diff"]] for r in result["items"]]),
        ("تكلفة مالهاش سعر شراء", ["المستند", "رقم السطر", "كود الصنف", "الصنف", "النوع", "التكلفة", "الكمية", "السبب"],
         [[r["ref"], r["line"], r["code"], r["name"], KIND[r["kind"]], r["cost"], r["qty"], _reasons(r)]
          for r in result["unmatched"]]),
        ("من غير سبب", head, stock(result["unexplained"])),
    ]
    book = Workbook()
    book.remove(book.active)
    for title, columns, rows in sheets:
        sheet = book.create_sheet(title)
        sheet.sheet_view.rightToLeft = True
        sheet.freeze_panes = "A2"
        sheet.append(columns)
        for cell in sheet[1]:
            cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="1F3A5F")
        for row in rows:
            sheet.append(row)
        for n, column in enumerate(columns):
            sheet.column_dimensions[chr(65 + n)].width = 45 if column in ("الصنف", "الاسم", "السبب") else 16
        sheet.auto_filter.ref = sheet.dimensions
    book.save(path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="compare_access_stock", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("access")
    parser.add_argument("--db", required=True)
    parser.add_argument("--before")
    parser.add_argument("--out", type=Path)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code or 0)
    settings = get_db().settings
    db = Database(replace(settings, db_name=args.db))
    start_admin_session(db)
    try:
        service = AccessCompareService(db)
        result = service.stock(read_access_docs(args.access), read_access_stock(args.access), read_q_store(args.access))
        books = service.books()
        before = None
        if args.before:
            old = Database(replace(settings, db_name=args.before))
            try:
                before = AccessCompareService(old).books(access_only=True)
            finally:
                old.close()
    finally:
        SESSION.clear()
        db.close()
    differences = AccessCompareService.differences(before, books) if before else []
    profit = _profit_rows(books, before)
    print(f"القاعدة: {args.db}" + (f" · قصاد: {args.before} (من غير اللي اتعمل من البرنامج)" if args.before else ""))
    print(f"أرصدة (صنف + نوع + تكلفة): {len(result['rows']):,} — متطابق {result['same']:,} · مختلف {len(result['different']):,}")
    for why, n in Counter(_reasons(r) or "من غير سبب" for r in result["different"]).most_common():
        print(f"  {n:>6,}  {why}")
    print(f"أصناف رصيدها الكلي مختلف: {len(result['items'])} من {result['items_total']:,}")
    print(f"فروق من غير سبب: {len(result['unexplained'])}")
    negative = sum((r["value"] for r in result["negatives"]), Decimal(0))
    print(f"أرصدة سالبة: {len(result['negatives'])} في البرنامج (قيمتها {negative:,.2f}) · {result['access_negatives']} في الأكسس")
    print("سطور من غير سعر شراء قريب:", " · ".join(
        f"{REASONS[k]} {n}" for k, n in Counter(r["reasons"][0] for r in result["unmatched"]).items()) or "مفيش")
    health = books["health"]
    print(f"القيود: {health['entries']:,} · مش متوازنة {health['unbalanced']} · المخزون في الدفتر {health['stock_value']:,.2f} "
          f"وفي الحسابات {health['stock_account']:,.2f}")
    if before:
        kinds = Counter(d["type"] for d in differences)
        print("أرصدة مختلفة عن قبل:", " · ".join(f"{TYPE[k]} {kinds[k]}" for k in TYPE))
    for year, title, old, new, diff in profit:
        print(f"  {year} {title}: " + (f"{old:,.2f} ← {new:,.2f} (فرق {diff:,.2f})" if before else f"{new:,.2f}"))
    if args.out:
        _workbook(args.out, result, differences, profit)
        print("الكشف:", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
