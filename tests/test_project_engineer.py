"""ربط أمر التوريد بمهندس المبيعات (12ب، المرحلة 3 — 0076): الاختيار من المهندسين · النسبة وأساسها · تحويل الأسماء
المكتوبة بالإيد · المهندس اللي عليه أمر مايتمسحش · جهازين · التقارير بنفس الأرقام."""
from __future__ import annotations

import shutil
import threading
from decimal import Decimal

import psycopg
import pytest

from app.database import migrator
from app.database.db import Database
from app.repositories.project_profitability_repository import ProjectProfitabilityRepository
from app.services.errors import BusinessError, ConcurrentEditError
from app.services.project_service import ProjectService
from app.services.sales_engineer_service import SalesEngineerService
from app.ui.common import messages
from tests.test_projects import env, ins, make_screen, payload, proj, qapp  # noqa: F401
from tests.test_sales_engineers import engineer


def stop(db, engineer_id):
    db.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [engineer_id])


def rename(service, engineer_id, name):
    row = service.get_engineer(engineer_id)
    service.save_engineer(engineer_id, {**row, "name_ar": name, "opening_amount": ""}, row["row_version"])


# ---- القاعدة -------------------------------------------------------------------------------
def test_order_columns_and_rules(env):
    db, cc = env["db"], env["cc"]["2101"]
    e = engineer(db, "أحمد علي")
    ins(db, "A-1", cc)
    row = proj(db, "A-1")
    assert (row["engineer_id"], row["commission_percent"], row["commission_basis"]) == (None, 0, "revenue")
    ins(db, "A-2", cc, engineer_id=e, commission_percent="2.5", commission_basis="profit")
    row = proj(db, "A-2")
    assert (row["commission_percent"], row["commission_basis"], row["sales_engineer"]) == (Decimal("2.50"), "profit", "أحمد علي")
    for bad in (dict(commission_percent=-1), dict(commission_percent="100.01"), dict(commission_basis="x")):
        with pytest.raises(psycopg.errors.CheckViolation):
            ins(db, "A-3", cc, engineer_id=e, **bad)
    with pytest.raises(psycopg.errors.CheckViolation):                    # نسبة من غير مهندس
        ins(db, "A-3", cc, commission_percent=1)
    with pytest.raises(psycopg.errors.RaiseException, match="مهندس المبيعات مش موجود"):
        ins(db, "A-3", cc, engineer_id=9999)
    with pytest.raises(psycopg.errors.RestrictViolation):
        db.execute("DELETE FROM party.sales_engineers WHERE id = %s", [e])


def test_stopped_engineer_stays_on_his_old_order_only(env):
    db, cc = env["db"], env["cc"]["2101"]
    e, other = engineer(db, "مهندس أول"), engineer(db, "مهندس تاني")
    ins(db, "A-1", cc, engineer_id=e)
    ins(db, "A-2", cc, engineer_id=other)
    stop(db, e)
    db.execute("UPDATE acc.projects SET notes = 'x', commission_percent = 3 WHERE code = 'A-1'")
    with pytest.raises(psycopg.errors.RaiseException, match="«مهندس أول» موقوف"):
        db.execute("UPDATE acc.projects SET engineer_id = %s WHERE code = 'A-2'", [e])
    with pytest.raises(psycopg.errors.RaiseException, match="موقوف"):
        ins(db, "A-3", cc, engineer_id=e)


def test_text_name_follows_the_engineer(env):
    """نسخة الاسم النص (لسه في القاعدة، والتقارير مابقتش بتقراها من المرحلة 4): بتمشي مع الاختيار والتغيير والشيل."""
    db, cc = env["db"], env["cc"]["2101"]
    a, b = engineer(db, "مهندس أول"), engineer(db, "مهندس تاني")
    ins(db, "A-1", cc, engineer_id=a)
    ins(db, "A-2", cc, engineer_id=b)
    name = lambda code: proj(db, code)["sales_engineer"]  # noqa: E731
    db.execute("UPDATE acc.projects SET engineer_id = %s WHERE code = 'A-1'", [b])
    assert name("A-1") == "مهندس تاني"
    rename(SalesEngineerService(db), b, "اسم جديد")
    assert (name("A-1"), name("A-2")) == ("اسم جديد", "اسم جديد")
    version = proj(db, "A-1")["row_version"]
    db.execute("UPDATE party.sales_engineers SET phone = '1' WHERE id = %s", [b])          # غير الاسم ← الأوامر مابتتلمسش
    assert proj(db, "A-1")["row_version"] == version
    db.execute("UPDATE acc.projects SET engineer_id = NULL WHERE code = 'A-1'")
    assert name("A-1") is None


@pytest.mark.empty_db               # سكريبتات جزئية ← محتاج قاعدة فاضية خالص
def test_upgrade_turns_typed_names_into_engineers(temp_db, tmp_path):
    db, old = temp_db, tmp_path / "migrations"
    old.mkdir()
    for f in migrator.migrations_dir().glob("*.sql"):
        if int(f.name[:4]) <= 75:
            shutil.copy(f, old / f.name)
    migrator.migrate(db, old)
    cc = db.fetch_value("SELECT id FROM acc.cost_centers WHERE code = '2101'")
    known = engineer(db, "منى سمير")
    stop(db, known)                                                         # موقوف وعليه أوامر قديمة ← يفضل عليها
    long = "م" * 255
    for i, name in enumerate(("أحمد علي", "احمد علي", None, "مني سمير", "منى سمير", long, "Omar", "OMAR"), 1):
        ins(db, f"O-{i}", cc, sales_engineer=name)
    before = db.fetch_all("SELECT (array_agg(left(sales_engineer, 200) ORDER BY id DESC))[1] AS name, count(*) AS orders "
                          "FROM acc.projects WHERE sales_engineer IS NOT NULL "
                          "GROUP BY lower(translate(sales_engineer, 'أإآ', 'ااا')) ORDER BY name")
    migrator.migrate(db)
    rows = db.fetch_all("SELECT p.code, e.code AS eng, p.sales_engineer AS text, e.name_ar AS name, p.commission_percent AS pct, "
                        "p.commission_basis AS basis FROM acc.projects p LEFT JOIN party.sales_engineers e "
                        "ON e.id = p.engineer_id ORDER BY p.code")
    assert [r["eng"] for r in rows] == ["ENG-002", "ENG-002", None, "ENG-003", "ENG-001", "ENG-004", "ENG-005", "ENG-005"]
    assert [r["name"] for r in rows] == ["احمد علي", "احمد علي", None, "مني سمير", "منى سمير", long[:200], "OMAR", "OMAR"]
    assert all(r["text"] == r["name"] and r["pct"] == 0 and r["basis"] == "revenue" for r in rows)
    after = ProjectProfitabilityRepository(db).engineers()                   # نفس المهندسين في فلتر التقارير ونفس عدد الأوامر
    assert [(r["name"], r["orders"]) for r in after] == [(r["name"], r["orders"]) for r in before]
    assert db.fetch_value("SELECT is_active FROM party.sales_engineers WHERE id = %s", [known]) is False
    assert engineer(db, "بعد التحويل")                                        # الترقيم بيكمّل بعدهم


# ---- الـ Service -----------------------------------------------------------------------------
def test_service_saves_engineer_and_rate(env):
    db, service = env["db"], env["service"]
    e = engineer(db, "أحمد علي")
    defaults = service.new_defaults()
    assert (defaults["engineer_id"], defaults["commission_percent"], defaults["commission_basis"]) == (None, 0, "revenue")
    pid = service.save_project(None, payload(env, engineer_id=e, commission_percent="2.5"))
    row = service.get_project(pid)
    assert (row["engineer_id"], row["engineer_code"], row["engineer_name"], row["engineer_active"]) == (e, "ENG-001", "أحمد علي", True)
    assert (row["commission_percent"], row["commission_basis"]) == (Decimal("2.50"), "revenue")
    service.save_project(pid, {**row, "commission_basis": "profit"}, row["row_version"])
    audit = db.fetch_value("SELECT details::text FROM sec.audit_log WHERE entity = 'acc.projects' ORDER BY id DESC LIMIT 1")
    assert "commission_basis" in audit and "profit" in audit
    for bad, text in ((dict(commission_percent="101"), "100"), (dict(commission_percent="-1"), "100"),
                      (dict(commission_percent="x"), "رقم"), (dict(commission_basis="x"), "إجمالي الإيرادات"),
                      (dict(engineer_id=None, commission_percent="1"), "اختار مهندس المبيعات"),
                      (dict(engineer_id=9999), "مهندس المبيعات مش موجود")):
        with pytest.raises(BusinessError, match=text):
            service.save_project(None, payload(env, **{"engineer_id": e, **bad}))
    row = service.get_project(pid)
    service.save_project(pid, {**row, "engineer_id": None, "commission_percent": 0}, row["row_version"])
    row = service.get_project(pid)
    assert (row["engineer_id"], row["engineer_name"], row["commission_basis"]) == (None, None, "revenue")


def test_engineer_choices(env):
    db, service = env["db"], env["service"]
    a, b = engineer(db, "مهندس أول"), engineer(db, "مهندس تاني")
    stop(db, b)
    assert [(r["id"], r["code"], r["name_ar"], r["is_active"]) for r in service.engineer_choices()] == \
           [(a, "ENG-001", "مهندس أول", True), (b, "ENG-002", "مهندس تاني", False)]
    assert [r["id"] for r in service.engineer_choices(b)] == [b]


def test_filter_orders_without_a_rate(env):
    """«من غير نسبة»: عليها مهندس ونسبتها صفر — والملغي برّه (مابيتصرفلوش نسبة)."""
    db, service, cc = env["db"], env["service"], env["cc"]["2101"]
    e = engineer(db)
    ins(db, "A-1", cc, engineer_id=e)
    ins(db, "A-2", cc, engineer_id=e, commission_percent=2)
    ins(db, "A-3", cc)
    ins(db, "A-4", cc, engineer_id=e, status="closed")
    ins(db, "A-5", cc, engineer_id=e, status="cancelled")
    assert sorted(r["code"] for r in service.list_projects(status="no_rate")) == ["A-1", "A-4"]
    assert service.count_projects(status="no_rate") == {"total": 2, "open": 1, "closed": 1, "cancelled": 0}


def test_engineer_with_orders_is_not_deleted(env):
    db, engineers = env["db"], SalesEngineerService(env["db"])
    e = engineer(db, "أحمد علي")
    pid = ins(db, "A-1", env["cc"]["2101"], engineer_id=e)
    with pytest.raises(BusinessError, match="«أحمد علي» عليه أوامر توريد \\(عددها: 1\\) — وقّفه بدل ما تمسحه"):
        engineers.delete_engineer(e, 1)
    db.execute("DELETE FROM acc.projects WHERE id = %s", [pid])
    engineers.delete_engineer(e, 1)
    assert engineers.get_engineer(e) is None


# ---- جهازين -----------------------------------------------------------------------------------
@pytest.fixture()
def device2(env):
    db = Database(env["db"].settings)
    yield db
    db.close()


def while_open(db, first, second):
    """الجهاز الأول عمل ``first`` ولسه ماخلّصش، والتاني بيعمل ``second`` ← لازم يستنى. بيرجّع غلط التاني (أو None)."""
    result: dict[str, object] = {}

    def run():
        try:
            second()
        except Exception as exc:  # noqa: BLE001
            result["error"] = exc

    with db.atomic() as tx:
        first(tx)
        worker = threading.Thread(target=run)
        worker.start()
        worker.join(0.7)
        assert worker.is_alive(), result
    worker.join(10)
    assert not worker.is_alive()
    return result.get("error")


def test_two_devices_stop_or_delete_while_choosing(env, device2):
    """جهاز بيوقف المهندس أو بيمسحه والتاني بيختاره لأمر في نفس اللحظة ← التاني بيستنى ويترفض."""
    db, other = env["db"], ProjectService(device2)
    a, b, c = engineer(db, "أول"), engineer(db, "تاني"), engineer(db, "تالت")
    choose = lambda e: lambda: other.save_project(None, payload(env, engineer_id=e))  # noqa: E731
    error = while_open(db, lambda tx: tx.execute("UPDATE party.sales_engineers SET is_active = false WHERE id = %s", [a]), choose(a))
    assert isinstance(error, BusinessError) and "موقوف" in str(error)
    error = while_open(db, lambda tx: tx.execute("DELETE FROM party.sales_engineers WHERE id = %s", [b]), choose(b))
    assert isinstance(error, BusinessError) and "مش موجود" in str(error)
    # العكس: الأمر اتحفظ على المهندس ولسه ماخلّصش، والتاني بيمسح المهندس ← بيستنى ويترفض
    error = while_open(db, lambda tx: tx.execute(
        "INSERT INTO acc.projects (code, name, cost_center_id, currency_code, engineer_id) VALUES ('A-1', 'x', %s, 'EGP', %s)",
        [env["cc"]["2101"], c]), lambda: SalesEngineerService(device2).delete_engineer(c, 1))
    assert isinstance(error, BusinessError) and "عليه أوامر توريد" in str(error)


def test_two_devices_rename_while_saving_an_order(env, device2):
    """جهاز بيغيّر اسم المهندس والتاني بيحفظ أمره ← من غير deadlock، والتاني يعرف إن الأمر اتغيّر."""
    db, service = env["db"], env["service"]
    e, x = engineer(db, "قديم"), engineer(db, "غيره")
    pid = service.save_project(None, payload(env, engineer_id=x))
    keep = service.save_project(None, payload(env, engineer_id=e))
    seen = service.get_project(keep)
    save = lambda: ProjectService(device2).save_project(keep, {**seen, "engineer_id": e, "notes": "y"}, seen["row_version"])  # noqa: E731
    error = while_open(db, lambda tx: tx.execute("UPDATE party.sales_engineers SET name_ar = 'جديد' WHERE id = %s", [e]), save)
    assert isinstance(error, ConcurrentEditError)
    # نفس اللحظة بالظبط: الاسم ماسك المهندس وبعدين عايز أمره، والحفظ عايز الأمر وبعدين المهندس
    seen = service.get_project(pid)

    def first(tx):
        tx.execute("SELECT 1 FROM party.sales_engineers WHERE id = %s FOR UPDATE", [e])
        moving.start()
        moving.join(0.7)
        tx.execute("UPDATE acc.projects SET notes = 'تغيير الاسم' WHERE id = %s", [pid])

    errors = []

    def move():
        try:
            ProjectService(device2).save_project(pid, {**seen, "engineer_id": e}, seen["row_version"])
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)

    moving = threading.Thread(target=move)
    with db.atomic() as tx:
        first(tx)
    moving.join(10)
    assert [type(x) for x in errors] == [ConcurrentEditError]


# ---- الشاشة ------------------------------------------------------------------------------------
@pytest.fixture()
def asked(env, monkeypatch):
    """أسئلة «نعم / لا» اللي ظهرت — والرد من ``asked.answer``."""
    class Asked(list):
        answer = True

    asked = Asked()
    monkeypatch.setattr(messages, "ask_yes_no", lambda _p, _t, text: asked.append(text) or asked.answer)
    return asked


@pytest.fixture()
def screen(env):
    """أمر على «مهندس أول» بنسبة 2.5% من صافي الربح، ومهندس تاني، وتالت موقوف."""
    db = env["db"]
    env["eng"] = [engineer(db, f"مهندس {n}") for n in ("أول", "تاني", "تالت")]
    stop(db, env["eng"][2])
    ins(db, "A-1", env["cc"]["2101"], engineer_id=env["eng"][0], commission_percent="2.5", commission_basis="profit")
    screen = make_screen(db)
    yield screen
    screen.close()


def test_screen_shows_and_saves_the_rate(env, screen, asked):
    db, (a, _b, _c) = env["db"], env["eng"]
    widgets = (screen.engineer, screen.engineer_find, screen.percent, screen.basis)
    assert screen.engineer.text() == "ENG-001 — مهندس أول" and screen.engineer.currentData() == a
    assert (screen.percent.value(), screen.basis.currentData(), screen.basis.currentText()) == (2.5, "profit", "صافي الربح")
    assert not any(w.isEnabled() for w in widgets)
    screen.edit_record()
    assert all(w.isEnabled() for w in widgets)
    screen.percent.setValue(3.25)
    screen.save()
    assert env["shown"][-1] == "saved" and not asked                       # نفس المهندس ← من غير تنبيه
    assert proj(db, "A-1")["commission_percent"] == Decimal("3.25")
    screen.new_record()                                                     # الجديد: فاضي وأساسه «إجمالي الإيرادات»
    assert (screen.engineer.currentData(), screen.percent.value(), screen.basis.currentText()) == (None, 0, "إجمالي الإيرادات")
    assert not screen.percent.isEnabled() and not screen.basis.isEnabled()  # النسبة بتتفتح بعد اختيار المهندس
    screen.engineer.set_value(a)
    assert screen.percent.isEnabled() and screen.basis.isEnabled()
    screen.percent.setValue(4)
    screen.basis.setCurrentIndex(1)
    screen.engineer.set_value(None)
    assert (screen.percent.value(), screen.basis.currentData(), screen.percent.isEnabled()) == (0, "revenue", False)
    screen.cancel()


def test_screen_new_order_does_not_take_a_stopped_engineer(env, screen):
    screen.new_record()
    screen.name_edit.setText("مشروع")
    screen.center.set_value(screen._center_rows()[0]["id"])
    screen.engineer.setText("مهندس تالت")
    screen.save()
    assert "المهندس «مهندس تالت» مش في القايمة" in env["shown"][-1] and screen.mode == "new"
    screen.engineer.setText("ENG-002")
    screen.save()
    assert env["shown"][-1] == "saved" and proj(env["db"], "Itec-001")["engineer_id"] == env["eng"][1]


def test_screen_keeps_a_stopped_engineer_on_his_order(env, screen, asked):
    db, (a, _b, _c) = env["db"], env["eng"]
    stop(db, a)
    screen.load(screen.current_id)
    assert screen.engineer.text() == "ENG-001 — مهندس أول (موقوف)"
    screen.edit_record()
    screen.notes.setText("ملاحظة")
    screen.save()
    row = proj(db, "A-1")
    assert (row["notes"], row["engineer_id"], row["commission_percent"]) == ("ملاحظة", a, Decimal("2.50")) and not asked


@pytest.mark.parametrize("to_none", [False, True])
def test_screen_warns_before_changing_the_engineer(env, screen, asked, to_none):
    db, (a, b, _c) = env["db"], env["eng"]
    new = None if to_none else b
    screen.edit_record()
    screen.engineer.set_value(new)
    asked.answer = False
    screen.save()                                                            # «لا» ← مفيش حاجة اتحفظت والفورم زي ما هو
    assert "مهندس أول" in asked[0] and ("من غير مهندس" if to_none else "مهندس تاني") in asked[0]
    assert screen.mode == "edit" and "saved" not in env["shown"] and proj(db, "A-1")["engineer_id"] == a
    asked.answer = True
    screen.save()
    assert env["shown"][-1] == "saved" and len(asked) == 2 and proj(db, "A-1")["engineer_id"] == new


def test_screen_filter_without_a_rate(env, screen):
    db = env["db"]
    ins(db, "A-2", env["cc"]["2101"], engineer_id=env["eng"][1])
    ins(db, "A-3", env["cc"]["2101"])
    chip = next(b for b in screen.status_buttons.buttons() if b.property("status") == "no_rate")
    assert chip.text() == "من غير نسبة"
    chip.click()
    assert [r["code"] for r in screen.table.rows] == ["A-2"]
    screen.load(screen.table.rows[0]["id"])
    screen.edit_record()
    screen.percent.setValue(2)
    screen.save()
    assert env["shown"][-1] == "saved" and screen.table.rows == []            # كملت نسبته ← طلع من القايمة
