"""شاشة «مهندسين المبيعات» (12ب، المرحلة 2): الحفظ وقيد رصيد أول المدة · الصلاحيات · جهازين · الشاشة ونافذة البحث."""
from __future__ import annotations

import datetime as dt
import threading
from decimal import Decimal

import pytest
from PySide6.QtCore import QDate, Qt
from PySide6.QtTest import QTest

from app.database.db import Database
from app.security.session import SESSION
from app.services import permission_registry as reg
from app.services.errors import BusinessError, ConcurrentEditError, PermissionDenied
from app.services.sales_engineer_service import SalesEngineerService
from app.ui.common import messages
from tests.helpers import raw_close_year
from tests.test_journal_entries import env, one, qapp, raw_entry  # noqa: F401
from tests.test_projects import ins
from tests.test_sales_engineers import D, default, entry_line

FIRST = dt.date(2026, 1, 1)


@pytest.fixture()
def service(env):
    raw_close_year(env["db"], "2025")
    return SalesEngineerService(env["db"])


def payload(name="م/ طارق منصور", amount="", side="cr", day=FIRST, **extra):
    return {"name_ar": name, "phone": "", "address": "", "opening_amount": amount, "opening_side": side,
            "opening_date": day, **extra}


def opening(db, engineer_id):
    """قيد رصيد المهندس: {الحساب: (مدين، دائن، المهندس، التاريخ، الحالة)} — «eng» = المستحقات."""
    due = default(db, "eng_payable")["code"]
    rows = db.fetch_all(
        "SELECT a.code, l.debit, l.credit, l.engineer_id, j.entry_date, j.status, j.source_no FROM acc.journal_entries j "
        "JOIN acc.journal_lines l ON l.entry_id = j.id JOIN acc.accounts a ON a.id = l.account_id "
        "WHERE j.source_type = 'engineer_opening' AND j.source_id = %s", [engineer_id])
    return {("eng" if r["code"] == due else r["code"]): r for r in rows}


def save(service, engineer_id=None, version=None, **data):
    return service.save_engineer(engineer_id, payload(**data), version)


# ---- الحفظ والقيد ------------------------------------------------------------------------------
def test_defaults_start_with_the_open_year(service):
    assert service.new_defaults() == {"code": "ENG-001", "opening_date": FIRST}


def test_save_posts_the_opening_entry(env, service):
    db = env["db"]
    a = save(service, amount="18,500.50", phone=" 01000003001 ", address="عنوان وهمي")
    row = service.get_engineer(a)
    assert (row["code"], row["phone"], row["address"], row["opening_balance"], row["opening_date"], row["is_active"]) == \
           ("ENG-001", "01000003001", "عنوان وهمي", Decimal("18500.50"), FIRST, True)
    e = opening(db, a)
    assert (e["34"]["debit"], e["eng"]["credit"]) == (Decimal("18500.50"),) * 2
    assert (e["eng"]["engineer_id"], e["eng"]["entry_date"], e["eng"]["status"], e["eng"]["source_no"]) == \
           (a, FIRST, "posted", "ENG-001")
    b = save(service, name="عليه رصيد", amount="4200", side="dr", day=dt.date(2026, 3, 1))
    e = opening(db, b)
    assert (e["eng"]["debit"], e["34"]["credit"], e["eng"]["entry_date"]) == (4200, 4200, dt.date(2026, 3, 1))
    assert service.get_engineer(b)["opening_balance"] == -4200
    assert opening(db, save(service, name="من غير رصيد")) == {}
    assert one(db, "SELECT count(*) FROM sec.audit_log WHERE entity = 'party.sales_engineers' AND action = 'create'") == 3


def test_changing_the_balance_replaces_the_entry(env, service):
    db = env["db"]
    a = save(service, amount="500")
    entry_id = one(db, "SELECT id FROM acc.journal_entries WHERE source_type = 'engineer_opening'")
    row = one(db, "SELECT row_version FROM acc.journal_entries WHERE id = %s", entry_id)
    save(service, a, 1, amount="500", name="اسم جديد")                                  # الرصيد زي ما هو ← القيد مايتلمسش
    assert one(db, "SELECT row_version FROM acc.journal_entries WHERE id = %s", entry_id) == row
    save(service, a, 2, amount="700", side="dr", day=D)
    e = opening(db, a)
    assert (e["eng"]["debit"], e["34"]["credit"], e["eng"]["entry_date"], e["eng"]["status"]) == (700, 700, D, "posted")
    assert one(db, "SELECT count(*) FROM acc.journal_entries") == 1
    save(service, a, 3, amount="0")
    assert opening(db, a) == {} and one(db, "SELECT count(*) FROM acc.journal_entries") == 0
    save(service, a, 4, amount="90")
    assert opening(db, a)["eng"]["credit"] == 90


@pytest.mark.parametrize("data, text", [
    (dict(name="  "), "اسم المهندس مطلوب"),
    (dict(name="ا" * 201), "أطول من المسموح"),
    (dict(phone="1" * 31), "أطول من المسموح"),
    (dict(amount="كلام"), "لازم يبقى رقم"),
    (dict(amount="-5"), "بالسالب"),
    (dict(amount="5.123"), "بقرشين"),
    (dict(amount="5", day=None), "تاريخ رصيد أول المدة"),
    (dict(amount="5", day=dt.date(2025, 6, 1)), "مقفولة"),
    (dict(amount="5", day=dt.date(2031, 1, 1)), "السنة المالية"),
])
def test_bad_data_is_refused(env, service, data, text):
    with pytest.raises(BusinessError, match=text):
        save(service, **data)
    assert one(env["db"], "SELECT count(*) FROM party.sales_engineers") == 0


def test_name_is_unique_whatever_the_hamza(service):
    a = save(service, name="أحمد علي")
    with pytest.raises(BusinessError, match="ENG-001"):
        save(service, name="احمد  علي")
    save(service, a, 1, name="احمد علي")                                                 # نفسه عادي


def test_a_failed_posting_saves_nothing(env, service):
    db = env["db"]
    a = save(service, amount="500")
    db.execute("UPDATE acc.default_accounts SET account_id = NULL WHERE key = 'eng_payable'")
    with pytest.raises(BusinessError, match="مش متحدد"):
        save(service, a, 1, amount="900", name="اسم تاني")
    row = service.get_engineer(a)
    assert (row["name_ar"], row["opening_balance"], row["row_version"]) == ("م/ طارق منصور", 500, 1)
    assert one(db, "SELECT total_debit FROM acc.journal_entries WHERE source_type = 'engineer_opening' AND source_id = %s "
                   "AND status = 'posted'", a) == 500


def test_closed_year_keeps_its_balance(env, service):
    db = env["db"]
    a = save(service, amount="500")
    db.execute("INSERT INTO core.fiscal_years (year_code, start_date, end_date) VALUES ('2027', '2027-01-01', '2027-12-31')")
    raw_close_year(db, "2026")
    save(service, a, 1, amount="500", phone="1")                                         # البيانات بس ← عادي
    for change in (dict(amount="600"), dict(amount="0"), dict(amount="500", day=dt.date(2027, 1, 1))):
        with pytest.raises(BusinessError, match="مقفولة"):
            save(service, a, 2, **change)
    assert service.new_defaults()["opening_date"] == dt.date(2027, 1, 1)


# ---- الأرصدة والقايمة ------------------------------------------------------------------------------
def move(db, engineer_id, debit=0, credit=0, status="posted"):
    """حركة على حساب المهندس قصاد الخزنة (زي صرف النسبة أو السداد)."""
    eid = raw_entry(db, D, lines=(("110101", credit, debit),))
    db.execute("INSERT INTO acc.journal_lines (entry_id, line_no, account_id, debit, credit, engineer_id) "
               "VALUES (%s, 2, %s, %s, %s, %s)", [eid, default(db, "eng_payable")["id"], debit, credit, engineer_id])
    if status == "posted":
        db.execute("UPDATE acc.journal_entries SET status = 'posted' WHERE id = %s", [eid])


def order(db, code, engineer_id, **extra):
    cc = one(db, "SELECT id FROM acc.cost_centers WHERE is_leaf AND is_active ORDER BY code LIMIT 1")
    return ins(db, code, cc, engineer_id=engineer_id, **extra)


@pytest.fixture()
def four(env, service):
    """له 500 وصرفنا له 1000 واندفع 600 · عليه 70 · من غير أي حركة · موقوف له 40."""
    db = env["db"]
    a, b = save(service, name="أحمد", amount="500", phone="0100"), save(service, name="عليه", amount="70", side="dr")
    c, d = save(service, name="فاضي"), save(service, name="موقوف", amount="40")
    move(db, a, credit=1000)
    move(db, a, debit=600)
    move(db, a, debit=9, status="draft")                                                  # المسودة برّه
    service.set_active(d, False, 1)
    order(db, "A-1", a, commission_percent="2.5", order_date=dt.date(2026, 1, 5))
    order(db, "A-2", a, commission_basis="profit", status="closed", order_date=dt.date(2026, 2, 5))
    return a, b, c, d


def test_overview_balances(service, four):
    result = service.overview()
    got = {r["name_ar"]: (r["orders"], r["due"], r["paid"], r["left"]) for r in result["rows"]}
    assert got == {"أحمد": (2, 1500, 600, 900), "عليه": (0, -70, 0, -70), "فاضي": (0, 0, 0, 0), "موقوف": (0, 40, 0, 40)}
    assert result["totals"] == {"count": 4, "active": 3, "stopped": 1, "due": 1470, "paid": 600, "left": 870}


@pytest.mark.parametrize("keyword, status, names", [
    ("", "active", ["أحمد", "عليه", "فاضي"]), ("", "stopped", ["موقوف"]), ("", "owed", ["أحمد", "موقوف"]),
    ("احمد", "all", ["أحمد"]), ("0100", "all", ["أحمد"]), ("eng-002", "all", ["عليه"]), ("فاضي", "owed", [])])
def test_overview_search_and_filters(service, four, keyword, status, names):
    result = service.overview(keyword, status)
    assert [r["name_ar"] for r in result["rows"]] == names
    assert result["totals"]["count"] == 4                                                   # الكروت على الكل دايماً


def test_orders_of_an_engineer(service, four):
    keys = ("code", "commission_percent", "commission_basis", "status")
    assert [tuple(r[k] for k in keys) for r in service.engineer_orders(four[0])] == \
           [("A-2", 0, "profit", "closed"), ("A-1", Decimal("2.50"), "revenue", "open")]
    assert service.engineer_orders(four[1]) == []


# ---- الإيقاف والحذف -----------------------------------------------------------------------------
def test_stop_and_start(env, service):
    a = save(service, amount="500")
    service.set_active(a, False, 1)
    assert service.get_engineer(a)["is_active"] is False
    save(service, a, 2, amount="500", phone="1")
    assert service.get_engineer(a)["is_active"] is False                                 # الحفظ مابيفعّلوش
    with pytest.raises(BusinessError, match="فعّله الأول"):
        save(service, a, 3, amount="600")
    service.set_active(a, True, 3)
    save(service, a, 4, amount="600")
    assert opening(env["db"], a)["eng"]["credit"] == 600


def test_delete_takes_its_own_entry_only(env, service):
    db = env["db"]
    a, b = save(service, amount="500"), save(service, name="عليه حركة", amount="300")
    service.delete_engineer(a, 1)
    assert service.get_engineer(a) is None and opening(db, a) == {}
    entry_line(db, default(db, "eng_payable")["id"], b)
    with pytest.raises(BusinessError, match="وقّفه"):
        service.delete_engineer(b, 1)
    assert opening(db, b)["eng"]["credit"] == 300


def test_permissions(env, service):
    a = save(service)
    for allowed, action in (({"create"}, lambda: save(service, name="x")), ({"edit"}, lambda: save(service, a, 1)),
                            ({"save"}, lambda: save(service, a, 1)), ({"save"}, lambda: service.set_active(a, False, 1)),
                            ({"edit", "save"}, lambda: service.delete_engineer(a, 1))):
        SESSION.start({"id": 1, "username": "clerk", "is_admin": False, "full_access": False},
                      {f"sales.sales_engineers.{p}" for p in allowed})
        with pytest.raises(PermissionDenied):
            action()


# ---- جهازين --------------------------------------------------------------------------------------
def test_two_devices(env, service):
    db, other = env["db"], SalesEngineerService(Database(env["db"].settings))
    result: dict = {}

    def run(call):
        try:
            result["id"] = call()
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    def behind(tx_work, call):
        """``call`` من الجهاز التاني وقت ما الأول ماسك الـ transaction."""
        result.clear()
        with db.atomic() as tx:
            tx_work(tx)
            worker = threading.Thread(target=run, args=(call,))
            worker.start()
            worker.join(0.6)
            assert worker.is_alive()                                                     # التاني مستني
        worker.join(10)
        assert not worker.is_alive()

    try:
        a = save(service, amount="500")
        save(other, a, 1, amount="700")
        for call in (lambda: save(service, a, 1, amount="900"), lambda: service.set_active(a, False, 1),
                     lambda: service.delete_engineer(a, 1)):
            with pytest.raises(ConcurrentEditError, match="جهاز تاني"):
                call()
        assert opening(db, a)["eng"]["credit"] == 700
        # نفس اللحظة: الاتنين بيعدّلوا رصيد نفس المهندس ← الأول يكسب والقيد واحد ومطابق للجدول
        behind(lambda tx: service._save(tx, a, service._clean(payload(amount="800")), 2),
               lambda: save(other, a, 2, amount="900"))
        assert isinstance(result.get("error"), ConcurrentEditError)
        assert opening(db, a)["eng"]["credit"] == service.get_engineer(a)["opening_balance"] == 800
        # نفس اللحظة: مهندسين جداد ← كودين مختلفين · ونفس الاسم ← واحد بس
        behind(lambda tx: service._save(tx, None, service._clean(payload("جديد 1")), None),
               lambda: save(other, name="جديد 2"))
        assert service.get_engineer(result["id"])["code"] == "ENG-003"
        behind(lambda tx: service._save(tx, None, service._clean(payload("نفس الاسم")), None),
               lambda: save(other, name="نفس الاسم"))
        assert isinstance(result.get("error"), BusinessError)
        # نفس اللحظة: اتنين مختلفين بيتغيّروا لنفس الاسم ← رسالة مفهومة مش خطأ قاعدة
        x, y = save(service, name="س"), save(service, name="ص")
        behind(lambda tx: service._save(tx, x, service._clean(payload("موحد")), 1), lambda: save(other, y, 1, name="موحد"))
        assert type(result.get("error")) is BusinessError and "نفس الاسم" in str(result["error"])
    finally:
        other.db.close()


# ---- الشاشة ----------------------------------------------------------------------------------------
@pytest.fixture()
def screen(env, service):
    from app.ui.screens.sales_engineers_screen import SalesEngineersScreen

    s = SalesEngineersScreen(service)
    s.setAttribute(Qt.WA_DontShowOnScreen)
    s.show()
    yield s
    s.mode = "view"
    s.close()


def cells(table, key):
    col = [k for k, _t in table.columns].index(key)
    return [table.item(r, col).text() for r in range(table.rowCount())]


def values(screen):
    return {key: card.number.text() for key, card in screen.cards.items()}


def test_screen_without_engineers(screen):
    assert screen.table.isVisible() and screen.search.isVisible() and screen.minimumSizeHint().width() <= 1000
    assert screen.current_id is None and screen.lookup_button.isEnabled()
    assert screen.opening_date.text() == f"01/01/{dt.date.today().year}"
    assert screen.new_button.isEnabled() and not screen.edit_button.isEnabled() and not screen.toggle_button.isEnabled()
    assert values(screen) == {"count": "0", "due": "0.00", "paid": "0.00", "left": "0.00"}


def test_screen_list_cards_and_orders(service, four, screen):
    screen.refresh_screen()
    assert values(screen) == {"count": "4", "due": "1,470.00", "paid": "600.00", "left": "870.00"}
    assert screen.cards["count"].note.text() == "3 نشط · 1 موقوف"
    assert cells(screen.table, "code") == ["ENG-001", "ENG-002", "ENG-003", "ENG-004"]
    assert [t.strip("⁦⁩") for t in cells(screen.table, "left")] == ["900.00", "-70.00", "0.00", "40.00"]
    assert cells(screen.table, "is_active")[2:] == ["نشط", "موقوف"]
    screen.table.select_id(four[0])
    assert screen.name_ar.text() == "أحمد" and cells(screen.orders_table, "code") == ["A-2", "A-1"]
    assert cells(screen.orders_table, "commission_basis") == ["صافي الربح", "إجمالي الإيرادات"]
    assert cells(screen.orders_table, "commission_percent") == ["لسه", "⁦2.50 %⁩"]
    screen.table.select_id(four[1])
    assert cells(screen.orders_table, "code") == []


def test_screen_opens_on_the_first_engineer(service, four, qapp):  # noqa: F811
    from app.ui.screens.sales_engineers_screen import SalesEngineersScreen

    s = SalesEngineersScreen(service)
    assert s.current_id == four[0] and s.table.current_id() == four[0] and s.orders_table.rowCount() == 2
    s.close()


def test_screen_filters(service, four, screen):
    chip = {b.property("status"): b for b in screen.status_buttons.buttons()}
    assert [b.text() for b in screen.status_buttons.buttons()] == ["الكل", "نشط", "موقوف", "ليه فلوس"]
    screen.load(four[1])
    chip["owed"].click()
    assert cells(screen.table, "code") == ["ENG-001", "ENG-004"] and screen.current_id is None      # المعروض اتخفى
    assert screen.count_label.text() == "عدد المهندسين: 2 · نشط 1 · موقوف 1" and values(screen)["count"] == "4"
    screen.load(four[3])
    screen.toggle_button.click()                                                            # القايمة والكروت بيتحدّثوا
    assert screen.cards["count"].note.text() == "4 نشط · 0 موقوف" and cells(screen.table, "is_active") == ["نشط", "نشط"]
    screen.edit_record()
    assert not any(b.isEnabled() for b in chip.values()) and not screen.search.isEnabled()
    screen.cancel()
    screen.new_record()
    assert screen.orders_table.rowCount() == 0
    screen.cancel()
    chip["all"].click()
    screen.search.setText("احمد")
    assert cells(screen.table, "code") == ["ENG-001"]


def test_screen_new_edit_stop_delete(env, service, screen):
    db, shown = env["db"], env["shown"]
    screen.new_record()
    assert "ENG-001" in screen.code_edit.text() and screen.opening_date.date() == QDate(2026, 1, 1)
    assert not screen.lookup_button.isEnabled()
    screen.name_ar.setText("م/ طارق منصور")
    screen.phone.setText("01000003001")
    screen.address.setText("عنوان وهمي")
    assert "مفيش قيد" in screen.entry_note.text()
    screen.amount.setText("18500.5")
    assert screen.entry_note.text().index("أرصدة افتتاحية") < screen.entry_note.text().index("مستحقات")
    screen.save()
    assert shown[-1] == "saved" and screen.mode == "view" and screen.code_edit.text() == "ENG-001"
    assert screen.amount.text() == "18,500.50" and screen.side() == "cr" and not screen.amount.isEnabled()
    a = screen.current_id
    screen.edit_record()
    screen.side_buttons["dr"].click()
    assert screen.entry_note.text().index("مستحقات") < screen.entry_note.text().index("أرصدة افتتاحية")
    screen.opening_date.setDate(QDate(2026, 5, 2))
    screen.save()
    assert opening(db, a)["eng"]["debit"] == Decimal("18500.50")
    assert screen.side() == "dr" and screen.opening_date.date() == QDate(2026, 5, 2)
    assert not screen.stopped_badge.isVisible()
    screen.toggle_button.click()
    assert screen.stopped_badge.isVisible() and service.get_engineer(a)["is_active"] is False
    screen.toggle_button.click()
    assert not screen.stopped_badge.isVisible()
    screen.edit_record()
    screen.amount.setText("كلام")
    screen.save()
    assert "لازم يبقى رقم" in shown[-1] and screen.mode == "edit"                               # اللي اتكتب بيفضل
    screen.cancel()
    assert screen.amount.text() == "18,500.50"
    screen.delete()
    assert screen.current_id is None and screen.name_ar.text() == "" and opening(db, a) == {}


def test_lookup_finds_by_code_name_or_phone(env, service, screen, monkeypatch):
    from app.ui.dialogs.lookup_dialog import LookupDialog

    save(service, name="م/ طارق منصور", phone="01000003001", address="عنوان وهمي")
    b = save(service, name="م/ دينا شوقي", phone="01000003002")
    service.set_active(b, False, 1)
    seen = []

    def drive(text):
        def fake(dialog):
            seen.append([title for _k, title in dialog.table.columns])
            dialog.search.setText(text)
            seen.append([dialog.table.item(r, 1).text() for r in range(dialog.table.rowCount())])
            dialog._choose()
            return dialog.result()
        monkeypatch.setattr(LookupDialog, "exec", fake)

    for text in ("ENG-002", "دينا", "3002"):
        screen.show_empty()
        drive(text)
        screen.lookup_button.click()
        assert screen.current_id == b and screen.phone.text() == "01000003002" and screen.edit_button.isEnabled()
    assert seen[0] == ["الكود", "اسم المهندس", "رقم الهاتف"]
    assert len(seen[1]) == 1 and "موقوف" in seen[1][0]
    drive("عنوان وهمي")                                                                   # البحث بالتلاتة بس
    screen.open_lookup()
    assert seen[-1] == [] and screen.current_id == b
    drive("ENG-001")
    screen.activateWindow()
    QTest.keyClick(screen, Qt.Key_F1)
    screen.edit_record()                                                                  # ويتعدّل عادي
    screen.phone.setText("55")
    screen.save()
    assert service.get_engineer(screen.current_id)["phone"] == "55"


def test_conflict_keeps_what_was_typed(env, service, screen, monkeypatch):
    a = save(service)
    screen.load(a)
    screen.edit_record()
    save(service, a, 1, phone="من جهاز تاني")
    asked = []
    monkeypatch.setattr(messages, "ask_conflict", lambda _p, exc: asked.append(exc) or False)
    screen.address.setText("كتبته أنا")
    screen.save()
    assert asked and screen.mode == "edit" and screen.address.text() == "كتبته أنا"
    screen.cancel()
    assert screen.phone.text() == "من جهاز تاني"


def test_export_has_every_column(service, four, screen, monkeypatch, tmp_path):
    from openpyxl import load_workbook
    from PySide6.QtWidgets import QFileDialog

    path = tmp_path / "e.xlsx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(path), ""))
    screen.refresh_screen()
    screen.export_excel()
    rows = [[str(v).strip("⁦⁩") if v is not None else None for v in r] for r in load_workbook(path).active.values]
    assert rows[0] == ["الكود", "المهندس", "الهاتف", "العنوان", "رصيد أول المدة", "تاريخ الرصيد", "الأوامر", "المستحق له",
                       "المدفوع له", "المتبقي له", "الحالة"]
    assert rows[1] == ["ENG-001", "أحمد", "0100", None, "500.00 له", "01/01/2026", "2", "1,500.00", "600.00", "900.00", "نشط"]
    assert len(rows) == 5 and rows[2][4] == "70.00 عليه"


def test_registered(qapp):  # noqa: F811
    from app.ui.screen_registry import SCREEN_FACTORIES

    target = reg.find_target("sales", "sales_engineers")
    assert target.name_ar == "مهندسين المبيعات" and "sales_engineers" in SCREEN_FACTORIES
    assert set(target.action_codes()) == {"view", "create", "edit", "save", "delete", "export"}
