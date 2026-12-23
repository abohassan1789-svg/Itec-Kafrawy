"""طباعة ملخص تكلفة وربحية الأوامر من شاشة البرنامج بقاعدة مؤقتة."""
import re
from datetime import timedelta
from threading import get_ident

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QPdfWriter
from PySide6.QtPdf import QPdfDocument
from PySide6.QtWidgets import QFileDialog

from app.printing import trade_report
from app.printing.header import CompanyLogo
from app.security.session import SESSION
from app.services.company_service import CompanyService
from app.services.errors import BusinessError, PermissionDenied
from app.services.project_profitability_service import ProjectProfitabilityService
from app.ui.common.report_preview import print_document
from app.ui.common.statement_preview import StatementPreview
from app.ui.screens import project_profitability_screen as ui
from tests.helpers import intercept_statement_preview
from tests.test_income_statement import Y0, Y1, entry, env, qapp
from tests.test_project_profitability import check_profit, setup_orders
from tests.test_sales_engineers import engineer
from tests.test_statement_preview import wait_for


@pytest.fixture
def screen(env, qapp, monkeypatch):
    setup_orders(env)
    CompanyService(env["db"]).seed_logo()
    monkeypatch.setattr(ui, "PAGE_SIZE", 2)
    s = ui.ProjectProfitabilityScreen(ProjectProfitabilityService(env["db"]), today=Y1)
    try:
        yield s
    finally:
        s.close()
        s.deleteLater()
        qapp.processEvents()


def preview(dlg, env):
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and dlg.output_allowed()
        return "\n".join(dlg.document.getAllText(i).text() for i in range(dlg.document.pageCount()))
    finally:
        dlg.reject()
        dlg.deleteLater()


def test_button_includes_all_orders_and_weighted_margin(screen, env, monkeypatch):
    assert hasattr(screen, "print_button") and screen.print_button.isEnabled()
    check_profit(env["db"], screen.result)
    screen.next_button.click()
    assert screen.page == 2
    seen = []

    def inspect(dlg):
        doc = dlg.document
        assert doc.pageCount() == 1
        size = doc.pagePointSize(0)
        assert 841 < size.width() < 843 and 594 < size.height() < 596
        content = doc.getAllText(0).text()
        assert screen.TITLE in content and "كل العملاء" in content
        assert all(v in content for v in ("توريد المصنع", "تركيب", "نقل", "توريدات", "بدون عميل", "ملغي",
                                          "3,250.00", "1,600.00", "125.00", "80.00%", "34.21%"))
        assert all(content.count(v) == 2 for v in ("11,900.00", "7,175.00", "4,725.00", "39.71%"))
        assert content.index("توريد المصنع") < content.index("تركيب") < content.index("توريدات") < content.index("نقل")
        seen.append(True)

    intercept_statement_preview(monkeypatch, inspect)
    screen.print_button.click()
    assert seen, env["shown"]


def test_filters_sort_visibility_and_pending_search(screen, env):
    screen.sort_combo.setCurrentIndex(screen.sort_combo.findData("margin"))
    for key in ("state", "customer", "margin", "buy"):
        screen.set_column_visible(key, False)
    dlg = screen._make_preview()
    screen.query.setText("902")
    assert not screen.print_button.isEnabled()
    screen.run()
    text = preview(dlg, env)
    assert text.index("تركيب") < text.index("توريد المصنع")
    assert "مقفول" not in text and "بدون عميل" not in text and "مشتريات مباشرة" not in text
    assert "80.00%" not in text and "39.71%" in text
    screen.customer_edit.setText("عميل مش موجود")                  # الاختيار الغلط مابيوسّعش الطباعة لـ «الكل»
    screen.customer_edit.editingFinished.emit()
    assert screen.customer_edit.currentData() is None
    with pytest.raises(BusinessError):
        screen._make_print_request()
    screen.customer_edit.set_value(0)
    screen.status_combo.setCurrentIndex(screen.status_combo.findData("closed"))
    screen.outcome_combo.setCurrentIndex(screen.outcome_combo.findData(-1))
    text = preview(screen._make_preview(), env)
    assert all(v in text for v in ("بدون عميل", "مقفول", "خاسر", "902", "125.00"))
    assert "0.00%" not in text and "توريدات" not in text
    assert text.count("مهندس المبيعات") == 1                       # عنوان عمود النسبة بس، من غير سطر الفلتر
    his = engineer(env["db"], "مهندس اختبار")
    env["db"].execute("UPDATE acc.projects SET engineer_id = %s WHERE code = 'Itec-902'", [his])
    screen.engineer_edit.set_value(his)
    text = preview(screen._make_preview(), env)
    assert text.count("مهندس المبيعات") == 2 and "مهندس اختبار" in text and "125.00" in text
    screen.reset()
    screen.outcome_combo.setCurrentIndex(screen.outcome_combo.findData(0))
    text = preview(screen._make_preview(), env)
    assert "توريدات" in text and "تركيب" not in text and "0.00%" in text
    screen.query.setText("لا يطابق")
    screen.run()
    assert "لا توجد" in preview(screen._make_preview(), env)
    screen.to_edit.setDate(ui._qdate(Y0 - timedelta(days=1)))
    assert not screen.print_button.isEnabled()


def test_permissions_rechecked_after_opening(screen, env, tmp_path, monkeypatch):
    view, export = "rep.project_profitability.view", "rep.project_profitability.export"
    SESSION.start({"id": SESSION.user_id}, {view, export})
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert dlg.output_allowed()
        path = tmp_path / "blocked.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(path), ""))
        SESSION.reload_permissions({view})
        dlg.save_pdf()
        assert dlg.cancelled.is_set() and not path.exists()
    finally:
        dlg.reject()
        dlg.deleteLater()
    for allowed in ({view}, {export}):
        SESSION.reload_permissions(allowed)
        screen.refresh_list()
        assert not screen.print_button.isEnabled()
        with pytest.raises(PermissionDenied):
            screen._make_print_request().build(None, lambda: False)


def test_loss_total_is_red_and_absent_buckets_are_dashes(screen, env, monkeypatch):
    screen.outcome_combo.setCurrentIndex(screen.outcome_combo.findData(-1))
    req = screen._make_print_request()
    totals, boxes = [], []
    draw, rectangle = trade_report.text, trade_report.box

    def capture(pdf, x, y, value, *args, **kw):
        if value == "إجمالي الأوامر" or totals:
            totals.append(value)
        draw(pdf, x, y, value, *args, **kw)

    def fill(pdf, x, y, width, height, color):
        boxes.append(color)
        rectangle(pdf, x, y, width, height, color)

    monkeypatch.setattr(trade_report, "text", capture)
    monkeypatch.setattr(trade_report, "box", fill)
    req.render(screen.result, CompanyService(env["db"]), req.columns, **req.options)
    assert trade_report.RED in boxes
    assert totals[1:10] == ["—", "125.00", "—", "—", "—", "—", "125.00", "-125.00", "—"]


def test_negative_total_margin_uses_loss_color(screen, env, monkeypatch):
    screen.query.setText("901")
    screen.run()
    pid = screen.result["rows"][0]["id"]
    # قيد جديد بعد تحميل الشاشة، متاح عند الضغط على الطباعة.
    entry(env["db"], Y0, "تكلفة", [("51", 2100, 0, {"prj": pid, "cc": env["cc_b"]}), ("110101", 0, 2100)])
    colors = []
    draw = trade_report.text

    def capture(pdf, x, y, value, size, color, *args, **kw):
        if value == "-25.00%":
            colors.append(color)
        draw(pdf, x, y, value, size, color, *args, **kw)

    monkeypatch.setattr(trade_report, "text", capture)
    screen._make_print_request().build(None, lambda: False)
    assert colors == [trade_report.RED] * 3  # البطاقة والسطر والإجمالي


def test_close_logo_failure_and_retry(screen, env, monkeypatch):
    dlg = screen._make_preview()
    dlg.reject()
    assert dlg.cancelled.is_set() and not dlg.output_allowed()
    dlg.deleteLater()
    with monkeypatch.context() as patch:
        patch.setattr(CompanyService, "get_logo", lambda self: (None, None))
        failed = screen._make_preview()
        wait_for(lambda: failed.cancelled.is_set())
        assert not failed.output_allowed() and "شعار" in env["shown"].pop()
        failed.deleteLater()
    assert "4,725.00" in preview(screen._make_preview(), env)


def test_continued_order_keeps_reference_and_counts_profit_once(screen, env, monkeypatch):
    screen.query.setText("901")
    screen.run()
    req = screen._make_print_request()
    result = screen.service.report(**req.filters)
    result["rows"][0]["item"] += " تمديدات المصنع " * 360 + " END"
    labels, logos = [], []
    draw, stamp = trade_report.text, CompanyLogo.draw

    def capture(pdf, x, y, value, *args, **kw):
        assert 10 < y < trade_report.H - 9
        labels.append(value)
        draw(pdf, x, y, value, *args, **kw)

    def logo(self, pdf, *args):
        logos.append(pdf.getPageNumber())
        stamp(self, pdf, *args)

    monkeypatch.setattr(trade_report, "text", capture)
    monkeypatch.setattr(CompanyLogo, "draw", logo)
    req.render(result, CompanyService(env["db"]), req.columns, **req.options)
    assert len(logos) > 1 and logos == list(range(1, len(logos) + 1))
    assert sum("تابع" in x and "Itec-901" in x for x in labels) == len(logos) - 1
    assert "END" in " ".join(labels)
    # بطاقة كل صفحة وسطر الأمر مرة ثم المنقول في كل صفحة تالية والإجمالي الأخير.
    assert labels.count("1,600.00") == 2 * len(logos) + 1
    assert labels.count("80.00%") == 2 * len(logos) + 1


def test_progressive_output_uses_one_query_and_carries_margin_without_revenue(screen, env, monkeypatch, tmp_path):
    db = env["db"]
    for i in range(42):
        pid = db.fetch_value("INSERT INTO acc.projects (code,name,cost_center_id,currency_code) "
                             "VALUES (%s,'تشغيل',%s,'EGP') RETURNING id", [f"870{i:03d}", env["cc_b"]])
        dim = {"prj": pid, "cc": env["cc_b"]}
        entry(db, Y0, "توريد", [("4101", 0, 100, dim), ("51", 65, 0, dim), ("110101", 35, 0)])
    screen.query.setText("870")
    screen.run()
    screen.set_column_visible("revenue", False)
    assert len(screen.result["rows"]) == 42
    calls, early = [], []
    repo = type(screen.service.repository)
    lines, receive = repo.lines, StatementPreview.set_pdf

    def fetch(self, *args, **kwargs):
        calls.append((get_ident(), self.db))
        return lines(self, *args, **kwargs)

    def load(self, data, *, complete=True):
        receive(self, data, complete=complete)
        if not complete:
            assert not self.output_allowed() and not any(b.isEnabled() for b in self.output_buttons)
            early.append(self.document.render(0, QSize(1060, 750)))

    monkeypatch.setattr(repo, "lines", fetch)
    monkeypatch.setattr(StatementPreview, "set_pdf", load)
    dlg = screen._make_preview()
    try:
        wait_for(lambda: not dlg.is_building or env["shown"])
        assert not env["shown"] and len(calls) == 1
        thread, worker = calls[0]
        assert thread != get_ident() and worker is not db and worker._conn is None
        doc = dlg.document
        assert doc.pageCount() > 2 and early == [doc.render(0, QSize(1060, 750))]
        codes = []
        for i in range(doc.pageCount()):
            page = doc.getAllText(i).text()
            if i:
                assert f"{35 * len(codes):,.2f}" in page and "منقول" in page
                assert not re.search(r"(?<![\d,.])0\.00(?!%)", page)  # لا مشتريات ولا مصروفات في المنقول
            ids = re.findall(r"870\d{3}", page)
            assert page.count("35.00%") == len(ids) + 1 + int(i > 0) + int(i == doc.pageCount() - 1)
            codes.extend(ids)
        assert codes == [f"870{i:03d}" for i in range(42)]
        assert page.count("1,470.00") == 2
        saved, printed = tmp_path / "saved.pdf", tmp_path / "printed.pdf"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_: (str(saved), ""))
        dlg.save_pdf()
        assert saved.read_bytes() == dlg.data
        writer = QPdfWriter(str(printed))
        writer.setResolution(96)
        print_document(doc, writer)
        del writer
        output = QPdfDocument(dlg)
        output.load(str(printed))
        assert output.pageCount() == doc.pageCount()
        output.close()
    finally:
        dlg.reject()
        dlg.deleteLater()
