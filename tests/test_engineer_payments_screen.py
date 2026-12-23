"""شاشة «سداد مهندسين المبيعات» (12ب، المرحلة 9 — النموذج 1 «زي شاشة صرف النسب»): الخانات والكروت والتنبيه وإنت بتكتب ·
الترحيل بسؤال فيه التنبيهات · جهاز تاني · إلغاء الترحيل والإلغاء والمسح · البحث والإكسل · الصلاحيات."""
from __future__ import annotations

import pytest
from openpyxl import load_workbook
from PySide6.QtWidgets import QFileDialog

from app.security.session import SESSION
from app.services import permission_registry as reg
from tests.test_engineer_commissions import (  # noqa: F401
    D, env, job, one, qapp,
)
from tests.test_engineer_commissions_screen import shown  # noqa: F401
from tests.test_engineer_payments import bank, draft, leave, owed, pay, service, team, treasury  # noqa: F401
from tests.test_sales_engineers import engineer


@pytest.fixture()
def screen(owed, shown):
    from app.ui.screens.engineer_payments_screen import EngineerPaymentsScreen

    screen = EngineerPaymentsScreen(service(owed["db"]))
    yield screen
    screen.mode = "view"
    screen.close()


def fill(screen, eng, amount="6000"):
    screen.new_record()
    screen.engineer.set_value(eng)
    screen.amount_edit.setText(amount)
    screen._refresh_side()


def cards(screen):
    return {k: c.number.text().strip("⁦⁩") for k, c in screen.cards.items()}


def grid(table):
    return [[(table.item(r, c).text() if table.item(r, c) else "").strip("⁦⁩") for c in range(table.columnCount())]
            for r in range(table.rowCount())]


def test_place_and_actions():
    target = reg.find_target("sales", "engineer_payments")
    assert target.name_ar == "سداد مهندسين المبيعات"
    assert set(target.action_codes()) == {"view", "create", "edit", "save", "delete", "export", "post", "unpost"}
    group = next(g for s in reg.SECTIONS if s.id == "sales" for g in s.groups if g.title == "مهندسين المبيعات")
    assert [t.code for t in group.targets] == ["sales_engineers", "engineer_commissions", "engineer_payments"]
    from app.ui import screen_registry
    assert "engineer_payments" in screen_registry.SCREEN_FACTORIES


def test_new_payment_from_pick_to_post(owed, screen, shown):
    db, e = owed["db"], owed["eng"]
    screen.new_record()
    assert screen.mode == "new" and screen.source.currentData() == treasury(db)            # أول خزنة جاهزة
    assert cards(screen) == dict.fromkeys(("due", "paid", "left", "amount", "after"), "—")
    assert "المهندس" in screen.warn_label.text() and not screen.quick_buttons["all"].isEnabled()
    screen.engineer.set_value(e)
    screen._refresh_side()
    assert cards(screen) == {"due": "15,000.00", "paid": "0.00", "left": "15,000.00", "amount": "—", "after": "—"}
    screen.quick_buttons["half"].click()
    assert screen.amount_edit.text() == "7,500.00"
    screen.amount_edit.setText("6,000")
    screen._refresh_side()
    assert (cards(screen)["amount"], cards(screen)["after"]) == ("6,000.00", "9,000.00")
    assert screen.warn_label.text().startswith("✔")
    assert grid(screen.movement_table) == [["EC-2026-00001", "30/06/2026", "A-1⁩ — أمر وهمي", "15,000.00", "0.00", "6,000.00", "9,000.00"]]
    assert [(r[2], r[3]) for r in grid(screen.entry_table)] == [("6,000.00", ""), ("", "6,000.00")]
    assert "أحمد علي" in screen.entry_table.item(0, 1).text()
    screen.save()
    assert shown[-1] == "saved" and screen.mode == "view" and "مسودة" in screen.status_label.text()
    assert screen.post_button.isEnabled() and not screen.unpost_button.isEnabled()
    screen.post_document()
    assert "6,000.00" in shown[-2] and "أحمد علي" in shown[-2] and "الخزينة الرئيسية" in shown[-2]    # السؤال: كام ولمين ومنين
    assert "EP-2026-00001" in shown[-1] and screen.number_edit.text() == "EP-2026-00001"
    assert cards(screen) == {"due": "15,000.00", "paid": "0.00", "left": "15,000.00", "amount": "6,000.00", "after": "9,000.00"}
    assert not screen.post_button.isEnabled() and screen.unpost_button.isEnabled() and not screen.edit_button.isEnabled()
    assert team(db, e)["left"] == 9000
    screen.tabs.setCurrentIndex(2)
    assert [r["label"] for r in screen.history.rows] == ["EP-2026-00001"]


def test_overpaying_is_told_then_allowed(owed, screen, shown):
    fill(screen, owed["eng"], "20000")
    assert "5,000.00" in screen.warn_label.text() and "النسبة الجاية" in screen.warn_label.text()
    assert cards(screen)["after"] == "-5,000.00" and "عليه" in screen.cards["after"].note.text()
    shown.answer = False
    screen.post_document()
    assert "5,000.00" in shown[-1] and one(owed["db"], "SELECT count(*) FROM cash.engineer_payments") == 0 and screen.mode == "new"
    shown.answer = True
    screen.post_document()
    assert screen.current_record["status"] == "posted" and team(owed["db"], owed["eng"])["left"] == -5000


def test_short_treasury_is_told(owed, screen, shown):
    leave(owed, 1000)
    fill(screen, owed["eng"])
    assert "ناقص 5,000.00" in screen.warn_label.text()
    assert screen.cash_cards["after"].number.text().strip("⁦⁩") == "-5,000.00"
    screen.post_document()
    assert "ناقص 5,000.00" in shown[-2] and screen.current_record["status"] == "posted"


def test_another_device_paid_him_meanwhile(owed, screen, shown):
    """الشاشة كاتبة إن الباقي 15,000، وجهاز تاني دفع 12,000 ← سؤال تاني بالرقم الجديد قبل ما الفلوس تطلع."""
    db, e = owed["db"], owed["eng"]
    fill(screen, e)
    pay(db, e, 12000)
    screen.post_document()
    assert "3,000.00" in shown[-2] and "3,000.00" not in shown[-3]
    assert team(db, e)["left"] == -3000 and screen.current_record["payment_no"] == "EP-2026-00002"
    fill(screen, e, "100")
    pay(db, e, 50)
    answers = iter([True, False])
    shown.__class__.answer = property(lambda _s: next(answers))
    screen.post_document()
    assert screen.mode == "new" and "-3,050.00" in cards(screen)["left"]                    # قال لأ ← الأرقام الجديدة قدامه
    assert one(db, "SELECT count(*) FROM cash.engineer_payments WHERE amount = 100") == 0


def test_reasons_that_stop_the_posting(owed, screen, shown):
    db, e = owed["db"], owed["eng"]
    stopped = engineer(db, "محمد سعيد")
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [stopped])
    for eng, amount, text in ((e, "", "المبلغ"), (e, "abc", "رقم"), (e, "0", "أكبر من صفر"), (stopped, "100", "موقوف")):
        fill(screen, eng, amount)
        assert text in screen.warn_label.text()
        screen.post_document()
        assert text in shown[-1]
    screen.engineer.set_value(e)
    screen.source.set_value(None)
    screen.post_document()
    assert "الخزنة" in shown[-1] and one(db, "SELECT count(*) FROM cash.engineer_payments") == 0


def test_bank_and_other_draft(owed, screen):
    db, e = owed["db"], owed["eng"]
    draft(db, e, 700)
    fill(screen, e)
    assert "700.00" in screen.warn_label.text() and "مسودة 1" in screen.warn_label.text()
    screen.kind_buttons["bank"].click()
    assert screen.source.currentData() == bank(db)                                         # أول حساب
    screen._refresh_side()
    assert "التحويل" in screen.reference_edit.placeholderText()
    screen.save()
    row = screen.current_record
    assert (row["source_kind"], row["bank_account_id"], row["treasury_id"]) == ("bank", bank(db), None)
    assert screen.kind_buttons["bank"].isChecked()


def test_unpost_cancel_and_delete(owed, screen, shown):
    db, e = owed["db"], owed["eng"]
    fill(screen, e)
    screen.post_document()
    screen.unpost_document()
    assert screen.current_record["status"] == "draft" and screen.delete_button.text() == "إلغاء السداد"
    screen.delete()
    assert screen.current_record["status"] == "cancelled" and "ملغي" in screen.status_label.text()
    assert not any(b.isEnabled() for b in (screen.edit_button, screen.post_button, screen.unpost_button, screen.delete_button))
    assert cards(screen)["after"] == "—" and "ملغي" in screen.warn_label.text()
    fill(screen, e, "10")
    screen.save()
    assert screen.delete_button.text() == "حذف"
    screen.delete()
    assert one(db, "SELECT count(*) FROM cash.engineer_payments") == 1 and screen.current_id is None


def test_paid_commission_message_reaches_the_commissions_screen(owed, shown):
    from app.ui.screens.engineer_commissions_screen import EngineerCommissionsScreen
    from tests.test_engineer_commissions import service as commissions

    pay(owed["db"], owed["eng"], 10000)
    screen = EngineerCommissionsScreen(commissions(owed["db"]))
    screen.unpost_document()
    assert "EP-2026-00001" in shown[-1] and screen.current_record["status"] == "posted"
    screen.close()


def test_edit_keeps_the_saved_values(owed, screen):
    db, e = owed["db"], owed["eng"]
    pid = draft(db, e, 700, reference_no="77", description="دفعة", payment_date=D(2026, 5, 3))
    screen.load(pid)
    screen.edit_record()
    saved = screen.collect()
    assert (saved["engineer_id"], saved["source_id"], saved["amount"], saved["reference_no"], saved["description"], saved["payment_date"]) \
        == (e, treasury(db), "700.00", "77", "دفعة", D(2026, 5, 3))
    assert screen.date_edit.text() == "03/05/2026"
    service(db).post(pid)                                                                  # جهاز تاني رحّلها
    screen.post_document()
    assert screen.current_record["status"] == "posted" or screen.mode == "edit"
    assert team(db, e)["paid"] == 700


def test_search_and_export(owed, screen, shown, monkeypatch, tmp_path):
    from app.ui.screens import engineer_payments_screen as module

    db, e = owed["db"], owed["eng"]
    a, b = pay(db, e, 1000), draft(db, e, 50, payment_date=D(2026, 7, 1))
    dialog = module.PaymentSearchDialog(service(db), screen.format_cell, screen)
    assert [r["id"] for r in dialog.table.rows] == [b, a] and "2 سداد" in dialog.count.text() and "1,000.00" in dialog.count.text()
    dialog.status.setCurrentIndex(2)
    assert [r["id"] for r in dialog.table.rows] == [a]
    dialog.table.select_index(0)
    dialog._choose()
    assert dialog.selected_id == a
    path = tmp_path / "x.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a, **_k: (str(path), ""))
    screen.export_excel()
    cells = [[c.value for c in r] for r in load_workbook(path).active.iter_rows()]
    assert any("EP-2026-00001" in map(str, r) for r in cells) and "2" in shown[-1]


def test_view_only_user(owed, shown):
    from app.ui.screens.engineer_payments_screen import EngineerPaymentsScreen

    pay(owed["db"], owed["eng"], 100)
    SESSION.start({"id": SESSION.user_id, "username": "x", "is_admin": False}, {"sales.engineer_payments.view"})
    screen = EngineerPaymentsScreen(service(owed["db"]))
    assert screen.number_edit.text() == "EP-2026-00001" and grid(screen.entry_table)
    for button in (screen.new_button, screen.edit_button, screen.post_button, screen.unpost_button, screen.delete_button):
        assert not button.isEnabled() or button.isHidden()
    screen.close()


def test_lost_connection_is_told_not_swallowed(owed, screen, shown, monkeypatch):
    fill(screen, owed["eng"])

    def boom(*_a, **_k):
        raise OSError("الاتصال اتقطع")

    monkeypatch.setattr(screen.service, "figures", boom)
    screen._refresh_side()
    assert screen.warn_label.text().startswith("⚠️") and set(cards(screen).values()) == {"—"}
