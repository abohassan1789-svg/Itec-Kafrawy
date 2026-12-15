"""كشف العملات المترحّل، مقارنة القيدين، الصلاحيات والتصدير."""
import datetime as dt
from copy import deepcopy
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services import navigation_service as nav
from app.services import permission_registry as reg
from app.services.errors import BusinessError, PermissionDenied
from app.services.fx_revaluation_report_service import FxRevaluationReportService
from tests.test_fx_revaluation import env, je, rate, ui, ver

NOV = dt.date(2026, 11, 1)
DEC = dt.date(2026, 12, 1)


def post(env, month=NOV, rates=None):
    svc = env["svc"]
    run = svc.save_draft(month, rates)
    svc.post(run, ver(svc, run))
    return run


def test_posted_snapshot_and_reversal(env):
    svc = FxRevaluationReportService(env["db"])
    rid = post(env)
    assert [r["id"] for r in svc.choices()] == [rid]
    result = svc.report(rid)
    assert (result["count"], result["gain"], result["loss"], result["value"]) == (3, 220, 50, 170)
    assert (result["book_amount"], result["new_amount"]) == (3130, 3300)
    assert result["matched"] and result["expected"] == result["closing"] == result["reverse"] == 270
    assert [e["entry_date"] for e in result["entries"]] == [dt.date(2026, 11, 30), DEC]
    assert [e["source_no"] for e in result["entries"]] == ["REV-2026-00001"] * 2
    assert [(x["currency"], x["value"]) for x in result["summary"]] == [("EUR", -50), ("USD", 220)]
    supplier = result["rows"][-1]
    assert (supplier["balance_fc"], supplier["rate"], supplier["new_amount"]) == (-50, 54, -2700)
    assert supplier["rate_date"] == dt.date(2026, 11, 28)
    env["svc"].unpost(rid, ver(env["svc"], rid))
    assert not svc.choices()
    with pytest.raises(BusinessError):
        svc.report(rid)


def test_saved_rate_and_filters(env):
    db = env["db"]
    svc = FxRevaluationReportService(db)
    rid = post(env, rates={"USD": "50.500123"})
    rate(db, "EUR", "2026-11-30", "55")
    assert svc.report(rid, currency="EUR")["rows"][0]["rate"] == 54
    result = svc.report(rid, currency="USD", kind="customer", keyword="النيل")
    assert result["filtered"] and result["count"] == 1
    row, = result["rows"]
    assert row["source"] == "يدوي" and row["rate_date"] is None
    assert row["rate"] == Decimal("50.500123") and row["value"] == Decimal("250.01")
    assert len(result["entries"][0]["lines"]) == 5
    assert svc.report(rid, keyword="110101")["count"] == 1
    assert not svc.report(rid, currency="USD", kind="supplier")["rows"]
    for filters in ({"currency": "XXX"}, {"kind": "invalid"}):
        with pytest.raises(BusinessError):
            svc.report(rid, **filters)


def test_zero_difference_and_zero_net(env):
    db = env["db"]
    svc = FxRevaluationReportService(db)
    je(db, "2026-10-01", [("110101", 480, 0, None, ("USD", 48, 10)), ("4101", 0, 480, None, None)])
    rate(db, "USD", "2026-10-31", "48")
    oct_id = post(env, dt.date(2026, 10, 1))
    r = svc.report(oct_id)
    assert r["count"] == 1 and not r["value"] and r["matched"] and not r["entries"]
    # نوفمبر: 220 + 20 أرباح قدام 240 خسارة. رغم إن الصافي صفر، لازم القيدين يظهروا.
    nov_id = post(env, rates={"EUR": "57.8"})
    r = svc.report(nov_id)
    assert r["value"] == 0 and r["gain"] == r["loss"] == 240
    assert r["matched"] and len(r["entries"]) == 2 and r["closing"] == 480


def test_year_boundary_and_pair_check(env, monkeypatch):
    svc = FxRevaluationReportService(env["db"])
    nov = post(env)
    env["db"].execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                      "('2027', '2027-01-01', '2027-12-31')")
    dec = post(env, DEC)
    assert [x["id"] for x in svc.choices()] == [dec, nov]
    assert svc.report(dec)["entries"][1]["entry_date"] == dt.date(2027, 1, 1)
    data = svc.repository.snapshot(dec)
    data[3][1]["lines"][0]["account_id"] = -1
    monkeypatch.setattr(svc.repository, "snapshot", lambda _: data)
    assert not svc.report(dec)["matched"]
    data[3].pop()
    assert not svc.report(dec)["matched"]


def test_reject_duplicate_and_balanced_wrong_offsets(env, monkeypatch):
    svc = FxRevaluationReportService(env["db"])
    rid = post(env)
    original = svc.repository.snapshot(rid)
    data = deepcopy(original)
    monkeypatch.setattr(svc.repository, "snapshot", lambda _: data)
    assert svc.report(rid)["matched"]
    data[3].append(deepcopy(data[3][0]))
    assert not svc.report(rid)["matched"]
    for side, code in (("debit", "5404"), ("credit", "4304")):
        data = deepcopy(original)
        for entry in data[3]:
            line = next(l for l in entry["lines"] if l["account_code"] == code)
            key = side if entry["source_type"] == "fx_revaluation" else (
                "credit" if side == "debit" else "debit")
            line[key] -= 10
            entry["lines"].append(dict(line, **{key: Decimal("10")}))
        r = svc.report(rid)
        assert r["expected"] == r["closing"] == r["reverse"] == 270
        assert not r["matched"]
    data = deepcopy(original)
    for entry in data[3]:
        # تبديل حسابات الأرباح والخسائر مع بقاء المدين والدائن متساويين في القيدين.
        gain, loss = [next(l for l in entry["lines"] if l["account_code"] == code) for code in ("4304", "5404")]
        for key in ("account_id", "account_type", "account_code"):
            gain[key], loss[key] = loss[key], gain[key]
    assert not svc.report(rid)["matched"]


def test_historical_accounts_and_changed_version(env):
    svc = FxRevaluationReportService(env["db"])
    rid = post(env)
    report = svc.report(rid)
    env["db"].execute("UPDATE acc.default_accounts SET account_id=(SELECT id FROM acc.accounts WHERE code='4301') "
                      "WHERE key='fx_unreal_gain'")
    assert svc.report(rid)["matched"]
    env["svc"].unpost(rid, ver(env["svc"], rid))
    env["svc"].post(rid, ver(env["svc"], rid))
    with pytest.raises(BusinessError):
        svc.check_current(report, export=True)
    assert svc.report(rid)["matched"]


def test_menu_and_permissions(env):
    from app.ui.screen_registry import SCREEN_FACTORIES
    svc = FxRevaluationReportService(env["db"])
    key = "fx_revaluation_report"
    target = reg.find_target("rep", key)
    assert key in SCREEN_FACTORIES and target.kind == "report" and target.action_codes() == ("view", "export")
    rid = env["svc"].save_draft(NOV)
    assert svc.choices() == []
    with pytest.raises(BusinessError):
        svc.report(rid)
    SESSION.start({"id": 1}, {"acc.fx_revaluation.view", svc.PERM + ".export"})
    assert nav.find_item(nav.menu_tree(SESSION.can), key) is None
    with pytest.raises(PermissionDenied):
        svc.choices()
    with pytest.raises(PermissionDenied):
        svc.report(rid)
    SESSION.reload_permissions({svc.PERM + ".view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), key)["title"] == "كشف إعادة تقييم العملات"
    with pytest.raises(PermissionDenied):
        svc.require_access(export=True)


def test_filters_lookup_details_export_and_refresh(ui, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from app.ui.screens import fx_revaluation_report_screen as screen

    svc = FxRevaluationReportService(ui["db"])
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.FxRevaluationReportScreen(svc)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1280, 720)
    s.show()
    ui["app"].processEvents()
    try:
        assert not s.result and not s.export_button.isEnabled() and not s.match_panel.isVisible()
        rid = post(ui)
        s.refresh_screen()
        assert not ui["shown"] and s.month_combo.currentData() == rid
        assert s.cards["value"].text() == "170.00" and s.match_panel.isVisible()
        assert s.breakdown.rowCount() == 3 and s.entries_button.isEnabled()
        s.next_button.click()
        assert s.page == 2 and s.table.rows[0]["kind"] == "customer"
        seen = []
        monkeypatch.setattr(screen.QDialog, "exec", lambda d: seen.append(d.findChild(screen.QTabWidget).count()))
        s.table.cellClicked.emit(0, 0)
        s.entries_button.click()
        assert seen == [2, 2]
        s.set_column_visible("source", True)
        path = tmp_path / "fx.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        book = load_workbook(path)
        assert book.sheetnames[1:] == ["ملخص العملات", "قيد التقييم", "القيد العكسي"]
        values = list(book.active.values)
        assert "مصدر السعر" in values[0] and len(values) == 5 and values[-1][-1] == 170
        assert list(book["قيد التقييم"].values)[-2][-2:] == (270, 270)
        assert list(book["القيد العكسي"].values)[-1][0] == "REV-2026-00001"
        s.currency_combo.setCurrentIndex(s.currency_combo.findData("EUR"))
        assert s.cards["value"].text() == "-50.00" and not s.match_panel.isVisible()
        assert s.all_button.isVisible() and not s.breakdown.rows
        s.export_excel()
        part = load_workbook(path)
        assert len(part.sheetnames) == 2 and list(part.active.values)[-1][-1] == -50
        s.all_button.click()
        assert s.result["count"] == 3 and s.match_panel.isVisible()
        monkeypatch.setattr(screen.LookupDialog, "exec", lambda d: setattr(d, "selected_id", 1) or True)
        s.lookup_shortcut.activated.emit()
        assert len(s.result["rows"]) == 1 and s.result["rows"][0]["kind"] == "customer"
        s.reset()
        s.item_edit.setText("مش موجود")
        s.item_edit.returnPressed.emit()
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        ui["svc"].unpost(rid, ver(ui["svc"], rid))
        path = tmp_path / "stale.xlsx"
        s.export_excel()
        assert not path.exists() and s.result is None
        s.refresh_screen()
        assert not s.result and not s.table.rows and not s.entries_button.isEnabled()
        ui["svc"].post(rid, ver(ui["svc"], rid))
        s.refresh_screen()
        SESSION.start({"id": 1}, {svc.PERM + ".view"})
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        s.export_excel()
        SESSION.reload_permissions(set())
        s.refresh_list()
        assert not s.result and not s.table.rows and not s.breakdown.rows
    finally:
        s.close()
        s.deleteLater()


def test_two_months_full_precision_and_small_dialog(ui, monkeypatch, tmp_path):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from app.ui.screens import fx_revaluation_report_screen as screen

    svc = FxRevaluationReportService(ui["db"])
    nov = post(ui, rates={"USD": "50.123456"})
    ui["db"].execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES "
                     "('2027', '2027-01-01', '2027-12-31')")
    dec = post(ui, DEC, rates={"USD": "52"})
    s = screen.FxRevaluationReportScreen(svc)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1000, 600)
    s.show()
    app = ui["app"]
    app.processEvents()
    try:
        assert s.month_combo.currentData() == dec
        s.kind_combo.setCurrentIndex(s.kind_combo.findData("supplier"))
        assert s.result["count"] == 1
        s.month_combo.setCurrentIndex(s.month_combo.findData(nov))
        assert s.result["count"] == 3 and not s.result["filtered"]
        assert "50.123456" in s.table.item(0, s.column_keys().index("rate")).text()
        path = tmp_path / "precision.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        book = load_workbook(path)
        rate_col = list(book.active.values)[0].index("سعر الإقفال") + 1
        assert book.active.cell(2, rate_col).value == 50.123456
        assert book.active.cell(2, rate_col).number_format == "0.0000##"

        def check_dialog(dialog):
            dialog.setAttribute(Qt.WA_DontShowOnScreen)
            dialog.show()
            app.processEvents()
            assert dialog.width() <= s.width() and dialog.height() <= s.height()
            tabs = dialog.findChild(screen.QTabWidget)
            for i, date_text in enumerate(("30/11/2026", "01/12/2026")):
                assert date_text in tabs.tabText(i) and "REV-2026-00001" in tabs.tabText(i)
                tabs.setCurrentIndex(i)
                app.processEvents()
                assert tabs.currentWidget().isVisibleTo(dialog)
            close = next(b for b in dialog.findChildren(screen.QPushButton) if b.text() == "إغلاق")
            assert close.isVisibleTo(dialog) and dialog.rect().contains(close.mapTo(dialog, close.rect().center()))
            QTest.mouseClick(close, Qt.LeftButton)
            assert dialog.result() == screen.QDialog.Accepted

        monkeypatch.setattr(screen.QDialog, "exec", check_dialog)
        s._details(0, 0)
        s.reset()
        assert s.month_combo.currentData() == dec and s.result["run"]["reverse_date"] == dt.date(2027, 1, 1)
    finally:
        s.close()
        s.deleteLater()
