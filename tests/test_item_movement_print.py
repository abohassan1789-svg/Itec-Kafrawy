"""طباعة حركة الصنف (النموذج ١ «كارت الصنف») على قاعدة مؤقتة."""
import random
from decimal import Decimal
from io import BytesIO

import pytest
from reportlab.pdfgen.canvas import Canvas

from app.printing import item_movement as printing
from app.printing.landscape import BOTTOM, CARDS_HEIGHT, CLOSING_HEIGHT, TABLE_TOP, paginate
from app.services.company_service import CompanyService
from app.services.item_movement_service import ItemMovementService
from app.ui.common import messages
from app.ui.screens import item_movement_screen as ui
from tests.helpers import check_print_guards, intercept_statement_preview, preview_pages, render_pages
from tests.test_stock_ledger import D1, D3, D5, env  # noqa: F401
from tests.test_warehouse_report import populate, qapp  # noqa: F401


@pytest.fixture
def shown(monkeypatch):
    errors = []
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: errors.append(str(exc)))
    return errors


@pytest.fixture
def screen(env, qapp, shown):
    CompanyService(env["db"]).seed_logo()
    populate(env)
    s = ui.ItemMovementScreen(ItemMovementService(env["db"]), today=D5)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def fake_result(counts, single=False):
    """حركات وهمية بأرصدة جارية صحيحة: كل حركة وارد 1، وكل رابع حركة تحويل بسطرين. single: أول صنف بس."""
    counts = counts[:1] if single else counts
    rows, items = [], []
    for n, count in enumerate(counts, 1):
        item = dict(item_id=n, code=f"ITM{n:03d}", name=f"صنف تجريبي رقم {n}", unit="متر", opening=Decimal(5),
                    received=Decimal(count), issued=Decimal(0), ending=Decimal(5 + count), count=count)
        items.append(item)
        if not count:
            rows.append(dict(item_totals=item, idle=True, seq=1, balance=item["opening"]))
        for k in range(count):
            transfer = k % 4 == 3
            rows.append(dict(item_totals=item, idle=False, seq=k + 1, qty=Decimal(1), received=Decimal(1),
                             issued=Decimal(0), before=Decimal(5 + k), balance=Decimal(6 + k), movement_date=D1,
                             source_no=f"DOC-{n}-{k + 1}", activity="تحويل وارد" if transfer else "مشتريات",
                             warehouse="المخزن الرئيسي", kind="فاتورة",
                             other_warehouse="مخزن الفرع" if transfer else None))
    totals = [dict(unit="متر", **{k: sum(i[k] for i in items) for k in ("opening", "received", "issued", "ending")})]
    result = dict(scope=dict(start=D1, end=D5, item=1 if single else None), rows=rows, totals=totals,
                  item_count=len(items), count=sum(counts), balanced=True)
    return dict(items[0], **result) if single else result


def test_button_prints_screen_state(screen, env, shown, monkeypatch):
    checked = []

    def inspect(dlg):
        size = dlg.document.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        txt = "\n".join(dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount()))
        for value in ("حركة الصنف", "01/03/2026", "05/03/2026", "كل المخازن", "كل الأصناف", "كارت الصنف",
                      "كابل نحاس", "مفتاح", "رصيد أول المدة", "رصيد آخر المدة", "مشتريات",
                      "تحويل صادر", "مخزن الفرع", "التراكمي", "2.125", "الأرصدة متطابقة", "أمين المخزن",
                      "صفحة 1", "2 صنف", "إجمالي الوارد"):
            assert value in txt, value
        assert "النوع" not in txt   # عمود النوع مخفي افتراضيًا زي الشاشة
        checked.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert checked, shown
    # الفلاتر والأعمدة بتتثبت وقت الضغط حتى لو الشاشة اتغيّرت والملف لسه بيتجهز.
    screen.warehouse_combo.setCurrentIndex(screen.warehouse_combo.findData(env["branch"]))
    screen.set_column_visible("activity", False)
    dlg = screen._make_preview()
    screen.warehouse_combo.setCurrentIndex(0)
    screen.set_column_visible("activity", True)
    txt = "\n".join(preview_pages(dlg))
    assert "مخزن الفرع" in txt and "تحويل" not in txt and "9" in txt
    screen.stock_combo.setCurrentIndex(screen.stock_combo.findData("statement"))
    screen.item_edit.set_value(env["item"])
    txt = "\n".join(preview_pages(screen._make_preview()))
    assert "بيان" in txt and "كابل نحاس" in txt and "مفتاح" not in txt and "18" in txt and "1 حركة" in txt


def test_carry_between_pages_idle_and_empty(screen, env, tmp_path):
    out = render_pages(screen, env["db"], tmp_path / "single.pdf", fake_result([150], single=True))
    assert len(out) >= 4 and all(f"صفحة {n}" in p for n, p in enumerate(out, 1))
    for n, page in enumerate(out[:-1], 1):
        assert f"لصفحة {n + 1}" in page and "أمين المخزن" not in page
        assert f"منقول من صفحة {n}" in out[n] and "تابع" in out[n]
    assert "رصيد أول المدة" in out[0] and "150 حركة" in out[-1] and "155" in out[-1]
    assert "رصيد آخر المدة" in out[-1] and "الأرصدة متطابقة" in out[-1]
    assert "رصيد أول المدة" not in out[1] and "إجمالي الوارد" not in out[1]
    many = render_pages(screen, env["db"], tmp_path / "all.pdf", fake_result([3, 0, 40, 0, 25, 1] * 4))
    joined = "\n".join(many)
    # 16 صنف ليهم حركة + بطاقة «رصيد آخر المدة» في أول صفحة.
    assert joined.count("بدون حركة في الفترة") == 8 and joined.count("رصيد آخر المدة") == 17
    assert "24 صنف" in many[0] and "رقم 24" in many[-1]
    # الرصيد الجاري الحقيقي: صنف بحركة واحدة في الفترة.
    screen.from_edit.setDate(screen.from_edit.date().addDays(2))
    screen.run()
    real = "\n".join(render_pages(screen, env["db"], tmp_path / "real.pdf"))
    assert "مفتاح" in real and "رصيد آخر المدة" in real and "الأرصدة متطابقة" in real
    screen.from_edit.setDate(screen.to_edit.date())
    screen.run()
    idle = "\n".join(render_pages(screen, env["db"], tmp_path / "idle.pdf"))
    assert "بدون حركة في الفترة" in idle and "مفتاح" in idle
    empty = render_pages(screen, env["db"], tmp_path / "empty.pdf", fake_result([]))
    assert len(empty) == 1 and "مفيش حركات مطابقة" in empty[0]


@pytest.mark.parametrize("seed", range(12))
def test_pages_never_overflow_or_strand_a_title(seed):
    """كل صفحة جوه حدودها بـ«يُرحّل» أو التوقيعات، وعنوان الصنف ورصيد أول المدة مايتسابوش آخر الصفحة."""
    rnd = random.Random(seed)
    counts = [rnd.choice((0, 0, 1, 2, 3, 7, 18, 31, 60)) for _ in range(rnd.randint(1, 40))]
    # بعمود «الحركة» التحويل بياخد سطرين، ومن غيره كل الحركات سطر واحد.
    keys = ("movement_date", "source_no", "activity" if seed % 2 else "kind", "warehouse", "balance")
    doc = printing._ItemMovement(Canvas(BytesIO()), fake_result(counts, single=seed % 5 == 0 and counts[0] > 0),
                                 None, [(k, k) for k in keys], "", False, None)
    lines, covered = doc.lines, 0
    for page, (start, end, last) in enumerate(paginate(
            doc._height, len(lines), TABLE_TOP + CARDS_HEIGHT + printing.HEAD, doc._top, doc._reserve,
            CLOSING_HEIGHT, doc._keep)):
        assert start == covered
        covered = end
        top = TABLE_TOP + CARDS_HEIGHT + printing.HEAD if not page else doc._top(start)
        used = top + sum(doc._height(i) for i in range(start, end))
        if last:
            assert end == len(lines) and used + CLOSING_HEIGHT <= BOTTOM
        else:
            assert end - start == 1 or (used + doc._reserve(end) <= BOTTOM and not doc._keep(end - 1))
    assert covered == len(lines)


def test_permissions_logo_cancel_and_failure(screen, shown, monkeypatch, tmp_path):
    check_print_guards(screen, shown, monkeypatch, tmp_path)
