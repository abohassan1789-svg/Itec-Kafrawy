"""شاشة «صرف نسب مهندسين المبيعات» (12ب، المرحلة 7 — النموذج 4): الاختيار والحساب والكروت · الحفظ والترحيل وإلغاؤه ·
التنبيه لو الأرقام اتغيّرت · جهاز تاني · البحث والإكسل · الصلاحيات."""
from __future__ import annotations

import pytest
from openpyxl import load_workbook
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services import permission_registry as reg
from app.ui.common import messages
from tests.test_engineer_commissions import (  # noqa: F401
    D, FEB, JAN, MAR, draft, env, job, one, order, qapp, sale, service,
)
from tests.test_sales_engineers import engineer


@pytest.fixture()
def shown(monkeypatch):
    """كل الرسايل والأسئلة اللي ظهرت — والرد من ``shown.answer``."""
    class Shown(list):
        answer = True

    shown = Shown()
    for name in ("info", "warn"):
        monkeypatch.setattr(messages, name, lambda _p, _t, text: shown.append(text))
    monkeypatch.setattr(messages, "show_error", lambda _p, _t, exc: shown.append(messages.error_text(exc)))
    monkeypatch.setattr(messages, "show_saved", lambda _p: shown.append("saved"))
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: shown.append(text) or shown.answer)
    monkeypatch.setattr(messages, "ask_conflict", lambda _p, exc: shown.append(messages.error_text(exc)) or shown.answer)
    return shown


@pytest.fixture()
def screen(job, shown, monkeypatch):
    from app.ui.screens import engineer_commissions_screen as module

    asked = job["changes"] = []
    monkeypatch.setattr(module, "ask_changes", lambda _p, exc, _b: asked.append(exc.changes) or shown.answer)
    screen = module.EngineerCommissionsScreen(service(job["db"]))
    yield screen
    screen.mode = "view"
    screen.close()


def fill(screen, eng, pid, period=JAN):
    screen.new_record()
    screen.engineer.set_value(eng)
    screen.order.set_value(pid)
    screen.set_period(*period)
    screen._refresh_side()


def cards(screen):
    return {k: c.number.text().strip("⁦⁩") for k, c in screen.cards.items()}


def test_place_and_actions():
    target = reg.find_target("sales", "engineer_commissions")
    assert target.name_ar == "صرف نسب مهندسين المبيعات"
    assert target.action_codes() == ("view", "create", "edit", "save", "delete", "export", "post", "unpost") or \
        set(target.action_codes()) == {"view", "create", "edit", "save", "delete", "export", "post", "unpost"}
    group = next(g for s in reg.SECTIONS if s.id == "sales" for g in s.groups if g.title == "مهندسين المبيعات")
    assert [t.code for t in group.targets] == ["sales_engineers", "engineer_commissions", "engineer_payments"]


def test_new_commission_from_pick_to_post(job, screen, shown):
    db, pid, e = job["db"], job["pid"], job["eng"]
    order(job, "B-1", e, status="cancelled")
    order(job, "B-2", e, status="closed")
    screen.new_record()
    assert screen.mode == "new" and not screen.order.isEnabled()                           # المهندس الأول
    screen.engineer.set_value(e)
    assert screen.order.isEnabled()
    texts = [r[2] for r in screen._order_rows()]
    assert any("B-2" in t and "(مقفول)" in t for t in texts) and not any("B-1" in t for t in texts)
    screen.order.set_value(pid)
    assert screen.period()[0] == D(2025, 1, 1)                                             # أول مرة ← أول السنة المفتوحة
    screen.set_period(*JAN)
    screen._refresh_side()
    assert cards(screen) == {"revenue": "500,000.00", "cost": "380,000.00", "profit": "120,000.00", "percent": "3%",
                             "total": "15,000.00"}
    assert "3% من إجمالي الإيرادات" in screen.rate_label.text()
    assert "120,000.00" in screen.order_note.text()                                        # من أول الأمر للعلم
    assert "15,000.00" in screen.balance_label.text() and "أحمد علي" in screen.balance_label.text()
    assert [screen.entry_table.item(r, 2).text() for r in range(screen.entry_table.rowCount())] == ["15,000.00", ""]
    screen.save()
    assert shown[-1] == "saved" and screen.mode == "view"
    assert "مسودة" in screen.status_label.text() and screen.post_button.isEnabled() and not screen.unpost_button.isEnabled()
    screen.post_document()
    assert "EC-2026-00001" in shown[-1] and screen.number_edit.text() == "EC-2026-00001"
    assert not screen.post_button.isEnabled() and screen.unpost_button.isEnabled() and not screen.edit_button.isEnabled()
    assert not screen.delete_button.isEnabled()
    assert one(db, "SELECT status FROM sales.engineer_commissions") == "posted"


def test_post_without_saving_first(job, screen, shown):
    fill(screen, job["eng"], job["pid"])
    shown.answer = False
    screen.post_document()
    assert "15,000.00" in shown[-1] and "أحمد علي" in shown[-1]                            # السؤال فيه لمين وكام
    assert one(job["db"], "SELECT count(*) FROM sales.engineer_commissions") == 0 and screen.mode == "new"
    shown.answer = True
    screen.post_document()
    assert (screen.mode, screen.current_record["commission_no"]) == ("view", "EC-2026-00001")


def test_explanation_of_a_deduction_is_on_the_screen(job, screen):
    db, pid, e = job["db"], job["pid"], job["eng"]
    service(db).post(draft(db, pid, JAN))
    sale(job, pid, "2026-01-25", -50000)
    sale(job, pid, "2026-02-10", 20000)
    fill(screen, e, pid, FEB)
    assert cards(screen)["total"] == "-900.00"
    text = screen.why_label.text()
    assert "خصم 1,500.00" in text and "هتتخصم من رصيده" in text
    assert screen.difference_table.rowCount() == 1 and "-1,500.00" in screen.difference_table.item(0, 6).text()
    screen.post_document()
    assert "خصم 1,500.00" in screen.why_label.text()                                       # وبعد الترحيل من المحفوظ
    assert [screen.entry_table.item(r, 3).text() for r in range(2)] == ["900.00", ""]
    screen.tabs.setCurrentIndex(2)
    assert [r["label"] for r in screen.history.rows] == ["EC-2026-00002", "EC-2026-00001"]


def test_reasons_that_stop_the_calculation(job, screen, shown):
    db, e = job["db"], job["eng"]
    no_rate = order(job, "B-1", e, 0)
    stopped = engineer(db, "محمد سعيد")
    his = order(job, "B-2", stopped)
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [stopped])
    for eng, pid, period, text in ((e, no_rate, JAN, "ماتحددتش"), (stopped, his, JAN, "موقوف"), (e, job["pid"], (JAN[1], JAN[0]), "قبل النهاية")):
        fill(screen, eng, pid, period)
        assert text in screen.why_label.text(), text
        assert cards(screen)["total"] == "—" and screen.entry_table.rowCount() == 0
        screen.save()
        assert text in shown[-1] and screen.mode == "new"                                  # الـ Service برضه بيرفض
        screen.cancel()
    draft(db, job["pid"], JAN)
    fill(screen, e, job["pid"])
    assert "مسودة 1" in screen.why_label.text()


def test_quick_periods(job, screen):
    draft(job["db"], job["pid"], JAN)
    screen.new_record()
    screen.engineer.set_value(job["eng"])
    screen.order.set_value(job["pid"])
    assert screen.period()[0] == FEB[0]
    screen.today = lambda: D(2026, 5, 14)
    for key, period in (("month", (D(2026, 4, 1), D(2026, 4, 30))), ("quarter", (D(2026, 1, 1), D(2026, 3, 31))),
                        ("year", (D(2026, 1, 1), D(2026, 12, 31))), ("next", (FEB[0], D(2026, 4, 30)))):
        screen.quick_buttons[key].click()
        assert screen.period() == period, key
    screen.today = lambda: D(2026, 1, 9)
    screen.quick_buttons["quarter"].click()
    assert screen.period() == (D(2025, 10, 1), D(2025, 12, 31))
    screen.quick_buttons["month"].click()
    assert screen.period() == (D(2025, 12, 1), D(2025, 12, 31))


def test_changed_figures_on_a_saved_draft(job, screen, shown):
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN)
    screen.load(cid)
    sale(job, pid, "2026-01-28", 100000)
    shown.answer = True
    screen.post_document()
    assert [c["label"] for c in job["changes"][-1]] == ["الإيراد", "ربح الفترة", "نسبة الفترة", "القيمة"]
    assert (screen.current_record["status"], cards(screen)["total"]) == ("draft", "18,000.00")   # اتحدّثت ومااترحّلتش
    screen.post_document()
    assert screen.current_record["status"] == "posted"


def test_changed_figures_while_typing(job, screen, shown):
    db, pid = job["db"], job["pid"]
    fill(screen, job["eng"], pid)
    sale(job, pid, "2026-01-28", 100000)
    screen.post_document()
    assert job["changes"] and screen.mode == "new" and cards(screen)["total"] == "18,000.00"
    assert one(db, "SELECT count(*) FROM sales.engineer_commissions") == 0
    screen.post_document()
    assert screen.current_record["status"] == "posted"


def test_unpost_cancel_and_delete(job, screen, shown):
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN)
    service(db).post(cid)
    screen.load(cid)
    screen.unpost_document()
    assert screen.current_record["status"] == "draft" and "EC-2026-00001" in shown[-1]
    assert screen.delete_button.text() == "إلغاء الحركة" and screen.delete_button.isEnabled()
    screen.delete()
    assert screen.current_record["status"] == "cancelled" and "ملغية" in screen.status_label.text()
    assert not any(b.isEnabled() for b in (screen.edit_button, screen.delete_button, screen.post_button, screen.unpost_button))
    fresh = draft(db, pid, JAN)
    screen.load(fresh)
    assert screen.delete_button.text() == "حذف"
    screen.delete()
    assert screen.current_id is None and service(db).get_commission(fresh) is None


def test_another_device_changed_it(job, screen, shown):
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN)
    screen.load(cid)
    screen.edit_record()
    service(db).refresh_draft(cid)                                                         # الجهاز التاني
    screen.note_edit.setText("كلامي")
    shown.answer = False
    monkey = messages.ask_save
    messages.ask_save = lambda _p: True
    try:
        screen.save()
    finally:
        messages.ask_save = monkey
    assert "جهاز تاني" in shown[-1] and screen.mode == "edit" and screen.note_edit.text() == "كلامي"
    screen.cancel()
    service(db).post(cid)
    shown.answer = True
    screen.post_document()                                                               # الشاشة فاكراها مسودة
    assert "جهاز تاني" in shown[-1] and screen.current_record["status"] == "posted"        # واتحدّثت لوحدها


def test_edit_keeps_the_saved_order(job, screen, shown):
    db, pid = job["db"], job["pid"]
    cid = draft(db, pid, JAN, notes="ملحوظة")
    screen.load(cid)
    assert (screen.engineer.currentData(), screen.order.currentData(), screen.period(), screen.note_edit.text()) == \
           (job["eng"], pid, JAN, "ملحوظة")
    assert not screen.engineer.isEnabled() and not screen.date_from.isEnabled()
    screen.edit_record()
    assert screen.order.isEnabled() and screen.period() == JAN
    screen.set_period(*MAR)
    screen.save()
    assert service(db).get_commission(cid)["date_from"] == MAR[0]


def test_search_and_export(job, screen, shown, monkeypatch, tmp_path):
    from app.ui.screens.engineer_commissions_screen import CommissionSearchDialog

    db, pid = job["db"], job["pid"]
    first, second = draft(db, pid, JAN), draft(db, pid, FEB)
    service(db).post(first)
    dialog = CommissionSearchDialog(screen.service, screen.format_cell, screen)
    try:
        assert {r["id"] for r in dialog.table.rows} == {first, second} and "2 حركة" in dialog.count.text()
        dialog.status.setCurrentIndex(dialog.status.findData("draft"))
        assert [r["id"] for r in dialog.table.rows] == [second]
        assert [dialog.status.itemData(i) for i in range(dialog.status.count())] == ["all", "draft", "posted", "cancelled"]
        dialog.status.setCurrentIndex(0)
        dialog.keyword.setText("EC-2026-00001")
        assert [r["id"] for r in dialog.table.rows] == [first]
        dialog.table.select_index(0)
        dialog._choose()
        assert dialog.selected_id == first
    finally:
        dialog.close()
    path = tmp_path / "x.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(path), ""))
    screen.export_excel()
    rows = [[c.value for c in r] for r in load_workbook(path).active.iter_rows()]
    assert rows[0][:3] == ["رقم الحركة", "التاريخ", "المهندس"] and len(rows) == 3
    assert "EC-2026-00001" in [r[0] for r in rows] and "15,000.00" in [c for r in rows for c in r]


def test_view_only_user(job, shown):
    from app.ui.screens.engineer_commissions_screen import EngineerCommissionsScreen

    draft(job["db"], job["pid"], JAN)
    SESSION.start({"id": 1}, {"sales.engineer_commissions.view"})
    screen = EngineerCommissionsScreen(service(job["db"]))
    try:
        assert cards(screen)["total"] == "15,000.00"                                       # بتفتح على آخر حركة
        for b in (screen.new_button, screen.edit_button, screen.save_button, screen.delete_button, screen.post_button,
                  screen.unpost_button, screen.export_button):
            assert not b.isEnabled()
        assert screen.find_button.isEnabled()
    finally:
        screen.close()


def test_lost_connection_is_told_not_swallowed(job, screen, shown, monkeypatch):
    fill(screen, job["eng"], job["pid"])

    def lost(*_a, **_k):
        raise RuntimeError("الاتصال اتقطع")

    for name in ("balances", "preview", "calculate"):
        with monkeypatch.context() as patch:
            patch.setattr(screen.service, name, lost)
            screen._refresh_side()
            assert "الاتصال اتقطع" in screen.why_label.text() and cards(screen)["total"] == "—", name
    screen._refresh_side()
    assert cards(screen)["total"] == "15,000.00"
    for name, action in (("orders", lambda: screen.engineer.set_value(engineer(job["db"], "محمد سعيد")) or screen._on_engineer(job["eng"])),
                         ("next_period", lambda: screen._on_order(job["pid"])),
                         ("next_period", lambda: screen._quick_period("next"))):
        with monkeypatch.context() as patch:
            patch.setattr(screen.service, name, lost)
            shown.clear()
            action()
            assert "الاتصال اتقطع" in shown[-1], name
