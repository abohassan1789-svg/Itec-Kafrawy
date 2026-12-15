"""الأصناف الراكدة · الأرصدة التاريخية، إعادة التوريد، والصلاحيات."""
import datetime as dt
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from PySide6.QtCore import Qt

from app.repositories.stock_count_repository import StockCountRepository
from app.security.session import SESSION
from app.services.errors import BusinessError, PermissionDenied
from app.services.stock_valuation_service import StockValuationService
from tests.test_fake_dispatches import D0, D1, D2, D3, data, env, item, line, qapp, to_virtual
from tests.test_stock_ledger import S, buy, post, sell


def service(e):
    from app.services.stagnant_items_service import StagnantItemsService
    return StagnantItemsService(e["db"])


def later(day, n):
    return day + dt.timedelta(days=n)


def sample(e):
    buy(e, 1, 70, 15, D0)
    sell(e, 1, 10, D1)
    buy(e, 2, 10, 50, D1, kind="statement")
    buy(e, 3, 15, 10, D2, it=e["item2"])


def test_historical_cutoff_and_no_issue(env):
    svc = service(env)
    sample(env)
    day = later(D1, 90)
    sell(env, 2, 2, later(day, 1))
    before = svc.report(later(day, -1))
    assert before["count"] == 0
    row, = svc.report(day)["rows"]
    assert (row["quantity"], row["days"], row["last_issue"], row["value"]) == (70, 90, D1, 1400)
    assert not svc.report(later(day, 1), state="issued")["rows"]
    idle = svc.report(later(day, 1), state="never")
    assert idle["never"] == idle["count"] == 1 and idle["rows"][0]["item_id"] == env["item2"]
    assert idle["rows"][0]["since"] == D2
    both = svc.report(day, days=60)
    assert both["value"] == StockValuationService(env["db"]).report(day)["value"] == 1550
    assert [r["days"] for r in both["rows"]] == [90, 89]
    statement = svc.report(day, stock_kind="statement")
    assert statement["count"] == statement["never"] == 1 and statement["value"] == 500
    lines = svc.details(both, env["item"], page_size=2)
    assert lines["pages"] == 2 and lines["balance"] == 70
    assert all(r["movement_date"] <= day for r in lines["rows"])
    assert svc.details(both, env["item"], page=2, page_size=2)["rows"][0]["movement_date"] == D0


def test_depletion_restock_and_negative(env):
    svc = service(env)
    buy(env, 1, 10, 20, D0)
    sell(env, 1, 10, D1)
    buy(env, 2, 5, 35, D3)
    buy(env, 3, 2, 12, D0, it=env["item2"])
    sell(env, 3, 4, D1, it=env["item2"], allow=True)
    assert svc.report(D2, days=1)["rows"] == []
    assert not svc.report(later(D3, 89))["rows"]
    row, = svc.report(later(D3, 90))["rows"]
    assert (row["quantity"], row["since"], row["last_issue"], row["days"]) == (5, D3, D1, 90)


def test_internal_transfer_stock_count_and_virtual(env):
    svc = service(env)
    db = env["db"]
    branch = db.fetch_value("INSERT INTO inv.warehouses(seq,name_ar) VALUES "
                            "((SELECT max(seq)+1 FROM inv.warehouses),'مخزن الفرع') RETURNING id")
    it = env["item"]
    buy(env, 101, 30, 5, D0)
    post(env, 101, [S(it, env["main"], -30), S(it, branch, 30, transfer_of=0)], D2, "transfer")
    post(env, 2, [S(it, branch, -2)], D3, "stock_adjustment")
    day = later(D0, 90)
    r, = svc.report(day)["rows"]
    assert r["quantity"] == 28 and r["days"] == 90 and r["last_issue"] is None
    assert svc.report(day, warehouse_id=branch)["count"] == 0
    assert svc.report(later(D2, 90), warehouse_id=branch)["count"] == 1
    to_virtual(env, it=env["item2"])
    env["service"].save_draft(None, data(env, [line(env, it=env["item2"], qty=3)]), post=True)
    assert not svc.report(day, warehouse_id=env["virtual"])["rows"]
    virtual = svc.report(later(D1, 90), warehouse_id=env["virtual"])
    row, = virtual["rows"]
    assert (row["quantity"], row["last_issue"]) == (7, D1)
    assert not virtual["show_cost"] and "value" not in row


def test_rank_units_denominators_and_ties(env):
    svc = service(env)
    db = env["db"]
    uid = db.fetch_value("SELECT id FROM inv.units WHERE NOT is_default ORDER BY id LIMIT 1")
    for n in range(17):
        it = item(db, f"منتج {n}")
        if n >= 11:
            db.execute("UPDATE inv.items SET unit_id=%s WHERE id=%s", [uid, it])
        buy(env, n+1, "2.125", 15, D0, it=it)
    day = later(D1, 100)
    assert len(svc.report(day)["rows"]) == 16
    result = svc.report(day, limit=5)
    assert result["count"] == 17 and len(result["rows"]) == 10
    assert result["value"] == Decimal("31.88") * 17
    for g in result["groups"]:
        assert g["count"] == (6 if g["unit_id"] == uid else 11)
        assert g["shown"]["share"] == Decimal(5)/g["count"]
        assert g["rows"][0]["share"] == Decimal(1)/g["count"]
        assert [r["rank"] for r in g["rows"]] == [1, 2, 3, 4, 5]
        codes = [r["code"] for r in g["rows"]]
        assert codes == sorted(codes)
    assert len(svc.report(day, unit_id=uid, limit=None)["rows"]) == 6


def test_permissions_and_validation(env, monkeypatch):
    svc = service(env)
    sample(env)
    day = later(D3, 120)
    for options in (dict(warehouse_id=-1), dict(days=0), dict(days=-1), dict(limit=2),
                    dict(days=1.5), dict(stock_kind="none"), dict(state="bad")):
        with pytest.raises(BusinessError):
            svc.report(day, **options)
    SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export"})
    monkeypatch.setattr(StockCountRepository, "average_costs", lambda *a, **kw: pytest.fail("cost"))
    result = svc.report(day)
    assert result["count"] == 2 and "value" not in result
    assert all("value" not in r for r in result["rows"] + result["groups"])
    SESSION.reload_permissions({svc.PERM + ".export"})
    for fn in (svc.choices, lambda: svc.report(day), lambda: svc.details(result, env["item"])):
        with pytest.raises(PermissionDenied):
            fn()


def test_screen_paging_details_and_export(env, qapp, monkeypatch, tmp_path):
    from app.ui.screens import stagnant_items_screen as ui
    from app.ui.screen_registry import SCREEN_FACTORIES
    from app.ui.dialogs.lookup_dialog import LookupDialog

    assert "stagnant_items" in SCREEN_FACTORIES
    sample(env)
    svc = service(env)
    monkeypatch.setattr(ui, "PAGE_SIZE", 1)
    s = ui.StagnantItemsScreen(svc, today=later(D3, 100))
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.resize(1280, 740)
    s.show()
    qapp.processEvents()
    try:
        assert s.days_edit.value() == 90 and s.cards["count"].text() == "2"
        assert s.limit_combo.currentData() == 10 and s.item_edit.currentData() == 0
        s.next_button.click()
        assert s.page == 2 and s.result["value"] == 1550
        seen = []
        monkeypatch.setattr(LookupDialog, "exec", lambda d: seen.append(d.table.rowCount()))
        s.lookup_shortcut.activated.emit()
        s.item_find.click()
        assert seen == [3, 3]
        monkeypatch.setattr(ui.QDialog, "exec", lambda d: seen.append(d.findChild(ui.DataTable).rows))
        s.table.cellClicked.emit(1, 1)
        assert seen[-1][0]["movement_date"] == D2
        s.set_column_visible("last_issue", False)
        path = tmp_path / "stagnant.xlsx"
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
        s.export_excel()
        wb = load_workbook(path)
        records = list(wb.active.values)
        assert len(records) == 4 and "آخر صرف" not in records[0] and "الوحدة" in records[0]
        assert records[-1][records[0].index("القيمة بالجنيه")] == 1550
        assert len(wb.sheetnames) == 2
        s.shortcuts[180].click()
        assert not s.table.rows and not s.export_button.isEnabled()
        s.reset()
        assert s.result["count"] == 2 and s.days_edit.value() == 90
        s.source_combo.setCurrentIndex(s.source_combo.findData("never"))
        assert s.result["count"] == 1
        SESSION.start({"id": 1}, {svc.PERM + ".view", svc.PERM + ".export"})
        s.export_excel()
        assert "value" not in s.shown_keys() and s.cards["value"].parentWidget().isHidden()
        wb = load_workbook(path)
        for sheet in wb:
            assert "القيمة" not in str(list(sheet.values))
        SESSION.reload_permissions({svc.PERM + ".view"})
        monkeypatch.setattr(ui.QFileDialog, "getSaveFileName", lambda *a: pytest.fail("export"))
        s.export_excel()
        SESSION.reload_permissions(set())
        s.run()
        assert s.result is None and not s.table.rows
    finally:
        s.close()
        s.deleteLater()


def test_details_reject_new_issue_even_when_final_balance_is_unchanged(env):
    svc = service(env)
    buy(env, 12, 25, 10, D0)
    report = svc.report(later(D0, 100))
    assert report["rows"][0]["last_issue"] is None
    sell(env, 15, 3, D2)
    buy(env, 16, 3, 10, D3)
    with pytest.raises(BusinessError, match="حدّث التقرير"):
        svc.details(report, env["item"])
    assert not svc.report(later(D0, 100))["rows"]
