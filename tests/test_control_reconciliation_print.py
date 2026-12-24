"""النموذج الثاني: التجميع والحدود وصلاحيات المخزون في المعاينة والحفظ."""
from concurrent.futures import CancelledError
from decimal import Decimal
from threading import get_ident

import pytest

from tests.test_control_reconciliation import D2, env, prepare, qapp
from tests.test_statement_preview import wait_for
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument

from app.printing import control_reconciliation as printing
from app.printing.header import CompanyLogo
from app.repositories.control_reconciliation_repository import ControlReconciliationRepository
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.control_reconciliation_service import ControlReconciliationService, STATES
from app.services.errors import BusinessError
from app.ui.screens import control_reconciliation_screen as ui
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview

PERMS = {ControlReconciliationService.PERM + "." + action for action in ("view", "export")}


@pytest.fixture
def opened(env, qapp, monkeypatch):
    prepare(env)
    CompanyService(env["db"]).seed_logo()
    SESSION.start({"id": SESSION.user_id}, PERMS | {ControlReconciliationService.SHOW_COST})
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    screen = ui.ControlReconciliationScreen(ControlReconciliationService(env["db"]), today=D2)
    dialogs = []

    def launch():
        dlg = screen._make_preview()
        dialogs.append(dlg)
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and dlg.output_allowed()
        return dlg

    yield screen, launch
    for dlg in dialogs:
        dlg.reject()
        dlg.deleteLater()
    screen.close()
    screen.deleteLater()
    qapp.processEvents()


def test_button_scope_filters_and_permission_recheck(opened, env, monkeypatch, tmp_path):
    s, launch = opened
    assert s.print_button.isEnabled() and s.result["stock"] and s.result["count"] == 4
    s.next_button.click()
    s.set_column_visible("side", False)
    calls = []
    original = ControlReconciliationService.report

    def report(self, **kw):
        r = original(self, **kw)
        calls.append((get_ident(), self.db, r))
        return r

    monkeypatch.setattr(ControlReconciliationService, "report", report)
    dlg = launch()
    assert not calls
    result = dlg.request.load(None)
    assert result == s.result and result is not s.result
    assert result["count"] == 4 and result["absolute"] == 150
    assert "side" not in dict(dlg.request.columns)
    full = dlg.document.getAllText(0).text()
    assert "1105" in full and "150.00" in full
    path = tmp_path / "accounts.pdf"
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
    dlg.save_pdf()
    assert path.read_bytes() == dlg.data
    path.unlink()
    SESSION.reload_permissions(PERMS)
    dlg.save_pdf()
    assert not path.exists() and dlg.cancelled.is_set() and env["shown"]
    env["shown"].clear()
    s.refresh_screen()
    dlg = launch()
    assert not calls[-1][2]["stock"] and "1105" not in dlg.document.getAllText(0).text()
    assert "عدا المخزون" in dlg.request.options["group"]
    dlg.reject()
    s.status_combo.setCurrentIndex(s.status_combo.findData("issues"))
    assert not s.print_button.isEnabled()
    s.reset()
    s.query.setText("1103")
    assert not s.print_button.isEnabled()
    s.run()
    dlg = launch()
    assert dlg.request.filters["keyword"] == "1103" and calls[-1][2]["count"] == 1
    SESSION.reload_permissions({s.service.PERM + ".view"})
    assert not dlg.output_allowed()
    s.refresh_list()
    assert not s.print_button.isEnabled()


def test_three_groups_and_long_continuation(env, monkeypatch):
    company = CompanyService(env["db"])
    company.seed_logo()
    rows = []
    for i, (state, amount) in enumerate((("ok", 0), ("review", 0), ("gap", 125), ("gap", -125),
                                        ("rounding", Decimal("0.04")))):
        rows.append(dict(state=state, item=f"ACCT{i}", group="الخزائن", side="مدين", detail=Decimal(300),
                         ledger=Decimal(300-amount), gap=Decimal(amount), note="تفاصيل للمراجعة " * (240 if i == 2 else 1)))
    r = dict(rows=rows, count=5, matched=2, issues=3, absolute=Decimal("250.04"), day=D2)
    labels, pages = [], []
    original = printing.text
    draw = CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < printing.H - 10
        labels.append(value)
        original(pdf, x, y, value, *args, **kw)

    def mark(self, pdf, *args):
        pages.append(pdf.getPageNumber())
        draw(self, pdf, *args)

    monkeypatch.setattr(printing, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", mark)
    cols = ui.ControlReconciliationScreen.COLUMNS
    printing.reconciliation_pdf(r, company, cols, colors=ui.COLORS)
    assert len(pages) > 1 and labels.count(printing.TITLE) == 2 * len(pages)
    assert labels.count("+125.00") == labels.count("-125.00") == 1
    assert any("250.00" in s for s in labels)
    assert any(s.startswith("تابع حساب") and "ACCT2" in s for s in labels)
    assert labels.index("ACCT2") < labels.index("ACCT1") < labels.index("ACCT0")
    assert labels.count("اعتماد") == 1
    assert all(any(s.startswith(t) for s in labels) for t in STATES.values())
    labels.clear()
    minimal = [(k, name) for k, name in cols if k in ("item", "status", "gap")]
    printing.reconciliation_pdf(r, company, minimal, colors=ui.COLORS)
    assert "الأستاذ" not in labels and "الملاحظة" not in labels and "الفرق" in labels
    with pytest.raises(CancelledError):
        printing.reconciliation_pdf(r, company, cols, colors=ui.COLORS, cancelled=lambda: True)
    with pytest.raises(BusinessError):
        printing.reconciliation_pdf(r, company, cols, colors=ui.COLORS, keyword="بحث " * 1300)
    labels.clear()
    printing.reconciliation_pdf(dict(r, rows=[], count=0, matched=0, issues=0, absolute=0), company, cols, colors=ui.COLORS)
    assert any("لا توجد حسابات" in s for s in labels)


def test_large_report_progressive_preview_and_print(opened, monkeypatch, tmp_path):
    s, launch = opened
    calls, first = [], []
    load = StatementPreview.set_pdf

    def summary(self, day, groups):
        calls.append(day)
        controls = [dict(id=i, kind="customers", code=str(900000+i), name="عميل تجريبي") for i in range(300)]
        totals = [dict(account_id=i, kind="customers", holder=None if i % 3 == 0 else "طرف", lines=20,
                       debit=Decimal("202.20"), credit=Decimal("0")) for i in range(300)]
        unlinked = [dict(entry_no="JV-1", source_no=None, debit=Decimal("10.11"), credit=Decimal("0"))] * 2
        return controls, totals, {(i, "customers"): unlinked for i in range(0, 300, 3)}, None

    def receive(self, data, *, complete=True):
        load(self, data, complete=complete)
        if not complete:
            assert not self.data and not any(b.isEnabled() for b in self.output_buttons)
            first.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(ControlReconciliationRepository, "summary", summary)
    monkeypatch.setattr(StatementPreview, "set_pdf", receive)
    s.group_combo.setCurrentIndex(s.group_combo.findData("customers"))
    calls.clear()
    dlg = launch()
    doc = dlg.document
    assert not calls and len(first) == 1 and doc.pageCount() > 10
    assert not first[0].isNull() and first[0] == doc.render(0, QSize(1060, 750))
    content = " ".join(doc.getAllText(i).text() for i in range(doc.pageCount()))
    assert all(content.count(str(900000+i)) == 1 for i in range(300))
    assert "20,220.00" in content and s.result["absolute"] == 20220
    size = doc.pagePointSize(0)
    assert 841 < size.width() < 843 and 594 < size.height() < 596
    path = tmp_path / "printed.pdf"
    writer = QPdfWriter(str(path))
    writer.setResolution(96)
    print_document(doc, writer)
    del writer
    printed = QPdfDocument(dlg)
    printed.load(str(path))
    assert printed.pageCount() == doc.pageCount()
    printed.close()


def test_bug02_remote_entry_blocks_mixed_workbook(opened, env, tmp_path, monkeypatch):
    from app.database.db import Database
    from tests.test_income_statement import entry
    from openpyxl import load_workbook

    s, launch = opened
    remote = Database(env["db"].settings)
    path = tmp_path / "match.xlsx"
    path.write_bytes(b"prior")
    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    try:
        before = s.result
        assert before["absolute"] == 150
        entry(remote, D2, "تغيير من جهاز آخر", [("1105", 123, 0), ("4101", 0, 123)])
        assert s.service.report(**s.filters())["absolute"] == 273
        dlg = launch()
        text = dlg.document.getAllText(0).text()
        assert "150.00" in text and "273.00" not in text
        dlg.reject()
        prompts = []
        monkeypatch.setattr(ui.messages, "ask_yes_no", lambda *a: prompts.append(a[-1]))
        s.export_excel()
        assert path.read_bytes() == b"prior" and s.result is before
        assert "أعد العرض" in prompts.pop()
        monkeypatch.setattr(ui.messages, "ask_yes_no", lambda *a: True)
        s.export_excel()
        book = load_workbook(path)
        assert len(book.worksheets) == 1
        values = [cell.value for row in book.active for cell in row]
        assert 150 in values and 273 not in values
        assert "ملخص العرض فقط" in str(values)
        book.close()
        s.run()
        assert s.result["absolute"] == 273
        s.export_excel()
        assert len(load_workbook(path).worksheets) > 1
        env["shown"].clear()
        assert "273.00" in launch().document.getAllText(0).text()
    finally:
        remote.close()


def test_bug02_new_cost_access_requires_refresh(opened, tmp_path, monkeypatch):
    screen, _ = opened
    SESSION.reload_permissions(PERMS)
    screen.run()
    assert not screen.result["stock"]
    path = tmp_path / "limited.xlsx"

    def choose(*_):
        SESSION.reload_permissions(PERMS | {screen.service.SHOW_COST})
        return str(path), ""

    monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", choose)
    screen.export_excel()
    assert not path.exists() and screen.result is None
    screen.run()
    assert screen.result["stock"]
    screen.export_excel()
    assert path.exists()
