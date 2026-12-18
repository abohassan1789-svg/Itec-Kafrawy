"""طباعة أرصدة الأصناف في كل المخازن (النموذج ٢ «جدول المخازن») على قاعدة مؤقتة."""
import random
from decimal import Decimal
from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from app.printing import item_warehouse_balances as printing
from app.printing.landscape import BOTTOM, CARDS_HEIGHT, TABLE_TOP, paginate
from app.services.company_service import CompanyService
from app.services.item_warehouse_balances_service import ItemWarehouseBalancesService
from app.ui.common import messages
from app.ui.screens import item_warehouse_balances_screen as ui
from tests.helpers import check_print_guards, intercept_statement_preview, preview_pages, render_pages
from tests.test_stock_ledger import D3, D5, buy, env  # noqa: F401
from tests.test_warehouse_report import other_unit_item, populate, qapp  # noqa: F401


@pytest.fixture
def shown(monkeypatch):
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    return errors


@pytest.fixture
def screen(env, qapp, shown):
    CompanyService(env["db"]).seed_logo()
    populate(env)
    s = ui.ItemWarehouseBalancesScreen(ItemWarehouseBalancesService(env["db"]), today=D5)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def fake_result(names, stores=3):
    """أصناف وهمية بأجزاء صحيحة: المخزن n فيه n+1 من كل صنف، وآخر مخزن وهمي."""
    warehouses = [dict(id=w, name=f"مخزن تجريبي رقم {w}", is_virtual=w == stores) for w in range(1, stores + 1)]
    rows = []
    for n, name in enumerate(names):
        parts = {w["id"]: dict(invoice=Decimal(w["id"] + 1), statement=Decimal(0), ending=Decimal(w["id"] + 1))
                 for w in warehouses}
        virtual = parts[stores]["ending"]
        ending = sum(p["ending"] for p in parts.values())
        rows.append(dict(id=n + 1, code=f"ITM{n:04d}", name=name, unit_id=1, unit="متر", parts=parts,
                         real=ending - virtual, virtual=virtual, invoice=ending, statement=Decimal(0), ending=ending,
                         largest=warehouses[-1]["name"], percent=virtual * 100 / ending, negative=False))
    totals = [dict(name="الإجمالي", unit="متر", total=True, **{k: sum(r[k] for r in rows)
                                                              for k in ("real", "virtual", "ending")},
                   parts={w["id"]: dict(ending=sum(r["parts"][w["id"]]["ending"] for r in rows))
                          for w in warehouses})] if rows else []
    return dict(scope=dict(end=D5, item=None, unit=None, kind=None), warehouses=warehouses, rows=rows,
                totals=totals, balanced=True)


def test_button_prints_screen_state(screen, env, shown, monkeypatch):
    checked = []

    def inspect(dlg):
        size = dlg.document.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = dlg.document.getAllText(0).text()
        for value in ("أرصدة الأصناف في كل المخازن", "05/03/2026", "فاتورة وبيان", "كل الأصناف", "كل الوحدات",
                      "رصيد كل مخزن", "المخازن الحقيقية", "المخازن الوهمية", "مخزن الفرع", "كابل نحاس", "125",
                      "2.125", "127.125", "91.2", "الأرصدة مطابقة", "أمين المخزن", "صفحة 1", "2 صنف",
                      "عدد الأصناف", "إجمالي الأرصدة", "أكبر رصيد في"):
            assert value in txt, value
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, shown
    # الفلاتر والأعمدة بتتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.to_edit.setDate(screen.to_edit.date().addDays(-2))
    screen.set_column_visible("distribution", False)
    screen.set_column_visible("largest", False)
    dlg = screen._make_preview()
    screen.to_edit.setDate(screen.to_edit.date().addDays(2))
    screen.set_column_visible("distribution", True)
    screen.set_column_visible("largest", True)
    txt = "\n".join(preview_pages(dlg))
    assert "03/03/2026" in txt and "مخزن الفرع" not in txt and "أكبر رصيد في" not in txt and "نسبته" in txt
    screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("statement"))
    screen.item_edit.set_value(env["item"])
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "بيان" in txt and "كابل نحاس" in txt and "1 صنف" in txt and "18" in txt and "2.125" not in txt


def test_units_mismatch_many_pages_and_empty(screen, env, tmp_path):
    other = other_unit_item(env["db"])
    buy(env, 20, 7, 20, D3, it=other)
    screen.refresh_screen()
    txt = "\n".join(render_pages(screen, env["db"], tmp_path / "units.pdf"))
    assert "صنف بوحدة مختلفة" in txt and txt.count("الإجمالي •") == 2 and "2 وحدات" in txt
    # صنف ووحدة مش بتوعه ← رسالة بدل جدول فاضي.
    screen.item_edit.set_value(env["item"])
    unit = env["db"].fetch_value("SELECT unit_id FROM inv.items WHERE id=%s", [other])
    screen.unit_combo.setCurrentIndex(screen.unit_combo.findData(unit))
    mismatch = render_pages(screen, env["db"], tmp_path / "mismatch.pdf")
    assert len(mismatch) == 1 and "وحدة الصنف مختلفة" in mismatch[0]
    names = ["كابل ألومنيوم مسلح"] * 90
    names[7] = "BEGIN " + "كابل ألومنيوم مسلح معزول " * 10 + "END"
    out = render_pages(screen, env["db"], tmp_path / "many.pdf", fake_result(names))
    assert len(out) >= 3 and all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    assert "الأرصدة مطابقة" in out[-1] and not any("أمين المخزن" in p for p in out[:-1])
    assert "عدد الأصناف" in out[0] and "عدد الأصناف" not in out[1] and "90 صنف" in out[0]
    joined = "\n".join(out)
    assert "BEGIN" in joined and "END" in joined and "0089ITM" in joined
    # ٩٠ صنف × (٢ + ٣ + ٤) = ٨١٠ في الإجمالي، و٣٦٠ في المخزن الوهمي.
    assert "810" in out[-1] and "360" in out[-1]
    wide = "\n".join(render_pages(screen, env["db"], tmp_path / "wide.pdf", fake_result(names[:5], stores=9)))
    assert "تجريبي" in wide and "10" in wide and "45" in wide
    empty = render_pages(screen, env["db"], tmp_path / "empty.pdf", fake_result([]))
    assert len(empty) == 1 and "مفيش أصناف مطابقة" in empty[0]


@pytest.mark.parametrize("seed", range(10))
def test_pages_never_overflow(seed):
    """كل صفحة جوه حدودها، وآخر صفحة فيها إجمالي كل وحدة والتوقيعات."""
    rnd = random.Random(seed)
    names = [("كابل نحاس معزول " * rnd.choice((1, 1, 1, 4, 9))).strip() for _ in range(rnd.randint(1, 120))]
    keys = ("name", "unit", "distribution", "ending") if seed % 2 else ("name", "unit", "largest", "ending")
    doc = printing._Balances(Canvas(BytesIO()), fake_result(names, stores=1 + seed % 4), None,
                             [(k, k) for k in keys], "", False, None)
    covered = 0
    for page, (start, end, last) in enumerate(paginate(doc._height, len(names), TABLE_TOP + CARDS_HEIGHT +
                                                       printing._Balances.HEAD, TABLE_TOP + printing._Balances.HEAD, tail=doc.tail)):
        assert start == covered and end > start
        covered = end
        used = (TABLE_TOP + CARDS_HEIGHT if not page else TABLE_TOP) + printing._Balances.HEAD
        used += sum(doc._height(i) for i in range(start, end))
        assert used + (doc.tail if last else 0) <= BOTTOM or end - start == 1
    assert covered == len(names)


def test_permissions_logo_cancel_and_failure(screen, shown, monkeypatch, tmp_path):
    check_print_guards(screen, shown, monkeypatch, tmp_path)
