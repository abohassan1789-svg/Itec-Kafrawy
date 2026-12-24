"""كشف الإهلاك · مطابقة قيود الشهر والبيع وحركة المجمع مع أرصدة كل أصل."""
import csv
from decimal import Decimal

import pytest
from openpyxl import load_workbook

from app.security.session import SESSION
from app.services.depreciation_report_service import DepreciationReportService
from app.services.errors import BusinessError, PermissionDenied
from tests.test_asset_disposals import M, add_asset, depreciate, doc, env, ui, ver
from tests.test_depreciation import add_asset as old_asset

MAR, APR, MAY, JUN = (M(2026, m, 1) for m in range(3, 7))


def test_posting_cutoff_and_categories(env):
    db = env["db"]
    svc = DepreciationReportService(db)
    assert svc.choices()[1] is None
    first = add_asset(env, "ماكينة")
    second = svc.choices()[0][1]["id"]
    add_asset(env, "أثاث", category_id=second, cost="38000.12")
    add_asset(env, "مسودة", post=False)
    depreciate(env, APR)  # قسطا مارس وأبريل في قيد أبريل
    env["dep"].save_draft(MAY)
    assert svc.choices()[1] == APR
    assert not svc.report(M(2026, 1, 1), M(2026, 2, 28))["rows"]
    march = svc.report(MAR, MAR)
    assert len(march["groups"]) == len(march["rows"]) == 2
    assert march["totals"]["book"] == Decimal("76000.12")
    assert march["totals"]["charge"] == 0
    report = svc.report(APR, MAY)
    assert report["last"] == M(2026, 5, 31)
    assert report["totals"]["charge"] == db.fetch_value(
        "SELECT sum(l.debit) FROM acc.journal_lines l JOIN acc.journal_entries e ON l.entry_id=e.id "
        "WHERE e.source_type='depreciation' AND e.status='posted'") == 4000
    row = report["rows"][0]
    assert row["id"] == first and row["charge"] == 2000 and row["book"] == 36000
    assert [d["booked"] for d in row["details"]] == [M(2026, 4, 30)] * 2
    assert row["details"][0]["period"] != row["details"][1]["period"]
    assert svc.report(MAY, MAY)["totals"]["before"] == 4000
    assert svc.report(APR, APR, category_id=second)["totals"]["book"] == Decimal("36000.12")
    assert svc.report(APR, APR, keyword=" ast-001 ")["rows"] == [row]
    assert not svc.report(APR, MAY, keyword="%")["rows"]
    with pytest.raises(BusinessError):
        svc.report(MAY, APR)


@pytest.mark.parametrize("kind,catch_up", [("cash", True), ("scrap", False)])
def test_disposal_and_reversal(env, kind, catch_up):
    svc = DepreciationReportService(env["db"])
    sale = env["svc"]
    aid = add_asset(env, "سيارة")
    depreciate(env, MAR)
    data = doc(env, (aid, "0" if kind == "scrap" else "32000"), kind=kind,
               day=M(2026, 5, 9), catch_up=catch_up)
    sid = sale.save_draft(None, data)
    assert svc.report(MAY, MAY)["totals"]["book"] == 37000
    sale.post(sid, ver(sale, sid))
    assert svc.choices()[1] == MAY
    assert svc.report(APR, APR)["totals"]["book"] == 37000
    row = svc.report(MAY, MAY)["rows"][0]
    assert row["before"] == 1000 and row["charge"] == (2000 if catch_up else 0)
    assert row["removed"] == row["before"] + row["charge"]
    assert row["end_cost"] == row["accum"] == row["book"] == 0
    assert row["details"][-1]["doc_no"].startswith("DSP-")
    assert row["charge"] == env["db"].fetch_value(
        "SELECT coalesce(sum(l.debit),0) FROM acc.journal_lines l JOIN acc.journal_entries e ON e.id=l.entry_id "
        "JOIN acc.asset_categories c ON c.expense_account_id=l.account_id "
        "WHERE c.id=%s AND e.source_type='asset_disposal' AND e.source_id=%s AND e.status='posted'",
        [row["category_id"], sid])
    assert not svc.report(JUN, JUN)["rows"]
    sale.unpost(sid, ver(sale, sid))
    assert svc.report(JUN, JUN)["totals"]["book"] == 37000


def test_opening_frozen_and_salvage(env):
    svc = DepreciationReportService(env["db"])
    old_asset(env, "قديم", kind="opening", opening_accum="16000")
    old_asset(env, "مكتمل", kind="opening", opening_accum="40000")
    add_asset(env, "واقف", depreciation_frozen=True)
    depreciate(env, MAR)
    old, done, frozen = svc.report(MAR, MAR)["rows"]
    assert (old["before"], old["charge"], old["book"]) == (16000, 3000, 23000)
    assert done["state"] == "مكتمل" and done["book"] == 2000 and not done["charge"]
    assert frozen["state"] == "موقوف" and frozen["book"] == 38000 and not frozen["charge"]
    assert frozen["details"][0]["activity"] == "موقوف"


def test_permissions(env):
    from app.services import navigation_service as nav
    from app.services import permission_registry as reg

    svc = DepreciationReportService(env["db"])
    target = reg.find_target("rep", "depreciation_report")
    assert target.kind == "report" and target.action_codes() == ("view", "export")
    assert target in next(g for g in reg.section("rep").groups if g.title == "تقارير الأصول").targets
    SESSION.start({"id": 1}, {"acc.depreciation.view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), target.code) is None
    with pytest.raises(PermissionDenied):
        svc.choices()
    with pytest.raises(PermissionDenied):
        svc.report(MAR, MAR)
    SESSION.reload_permissions({"rep.depreciation_report.view"})
    assert nav.find_item(nav.menu_tree(SESSION.can), target.code)["title"] == "تقرير الإهلاك"
    assert not svc.report(MAR, MAR)["rows"]


def test_screen_group_paging_filters_details_and_export(ui, monkeypatch, tmp_path):
    from app.ui.screens import depreciation_report_screen as screen
    from app.ui.screen_registry import SCREEN_FACTORIES
    from PySide6.QtCore import Qt

    assert "depreciation_report" in SCREEN_FACTORIES
    svc = DepreciationReportService(ui["db"])
    cat = svc.choices()[0][1]["id"]
    add_asset(ui, "ماكينة تعبئة")
    add_asset(ui, "طابعة")
    add_asset(ui, "أثاث", category_id=cat)
    depreciate(ui, MAR, APR, MAY)
    monkeypatch.setattr(screen, "PAGE_SIZE", 1)
    s = screen.DepreciationReportScreen(svc)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1300, 730)
    s.show()
    ui["app"].processEvents()
    try:
        assert not ui["shown"]
        assert s.result["first"] == MAR and s.result["last"] == M(2026, 5, 31)
        assert s.cards["charge"].text() == "9,000.00"
        assert s.table.rows[0]["charge"] == 6000 and s.table.rows[-1]["book"] == 105000
        s.next_button.click()
        assert s.page == 2 and "طابعة" in s.table.rows[1]["description"]
        s.previous.click()
        s.table.cellClicked.emit(0, 0)
        assert s.folded and len(s.table.rows) == 2
        s.fold_button.click()
        assert len(s.folded) == 2
        s.set_column_visible("removed", False)
        path = tmp_path / "depreciation.xlsx"
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *args: (str(path), ""))
        s.export_excel()
        wb = load_workbook(path)
        assert wb.sheetnames == ["الأصول", "الفئات"]
        records = list(wb.active.values)
        assert len(records) == 6 and "مجمّع المستبعد" not in records[1]
        assert records[-1][-1] == 105000 and list(wb["الفئات"].values)[-1][-1] == 105000
        path = tmp_path / "assets.csv"
        s.export_excel()
        with path.open(encoding="utf-8-sig", newline="") as stream:
            exported = list(csv.DictReader(stream))
        assert len(exported) == 3 and "مجمّع المستبعد" not in exported[0]
        assert sum(Decimal(r["القيمة الدفترية"]) for r in exported) == 105000
        s.fold_button.click()
        seen = []
        monkeypatch.setattr(screen.QDialog, "exec", lambda d: seen.append(d.findChild(screen.DataTable).rows))
        s.table.cellClicked.emit(1, 0)
        assert len(seen[0]) == 3 and seen[0][-1]["book"] == 35000
        s.category_combo.setCurrentIndex(s.category_combo.findData(cat))
        assert s.result["totals"]["charge"] == 3000
        s.search.setText("ماكينة")
        s.search.returnPressed.emit()
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        s.shortcuts["last"].click()
        assert s.result["totals"]["charge"] == 3000
        s.to_edit.setDate(screen._qdate(MAR))
        assert not s.table.rows and not s.result
        s.reset()
        SESSION.start({"id": 1}, {svc.PERM + ".view"})
        monkeypatch.setattr(screen.QFileDialog, "getSaveFileName", lambda *args: pytest.fail("export"))
        s.export_excel()
        SESSION.reload_permissions(set())
        s.run()
        assert not s.table.rows and s.result is None
    finally:
        s.close()
        s.deleteLater()


def test_no_runs_and_unposting(ui):
    from app.ui.screens.depreciation_report_screen import DepreciationReportScreen

    svc = DepreciationReportService(ui["db"])
    s = DepreciationReportScreen(svc, today=MAY)
    try:
        assert not s.shortcuts["last"].isEnabled() and not s.export_button.isEnabled()
        add_asset(ui, "معدة")
        s.refresh_screen()
        assert s.result["totals"]["book"] == 38000
        run, = depreciate(ui, MAY)
        s.refresh_screen()
        assert s.result["totals"]["charge"] == 3000 and s.shortcuts["last"].isEnabled()
        ui["dep"].unpost(run, ui["dep"].get_run(run)["row_version"])
        s.refresh_screen()
        assert not s.shortcuts["last"].isEnabled()
        assert s.result["totals"]["charge"] == 0 and not s.result["rows"][0]["details"]
    finally:
        s.close()
        s.deleteLater()


def test_sec01_depreciation_page(ui, remote_reader):
    from app.ui.screens.depreciation_report_screen import DepreciationReportScreen

    add_asset(ui, "طابعة")
    depreciate(ui, MAR, APR)
    svc = DepreciationReportService(ui["db"])
    revoke = remote_reader(svc.PERM + ".view")
    screen = DepreciationReportScreen(svc)
    try:
        assert screen.table.rows
        revoke(svc.PERM + ".view")
        screen._page(1)
        assert screen.result is None and not screen.table.rows
    finally:
        screen.deleteLater()
