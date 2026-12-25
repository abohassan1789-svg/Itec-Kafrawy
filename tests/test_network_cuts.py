"""اللي تجربة السيرفر والـ 20 جهاز طلّعته (``perf_tests/results/trial_server.md``):

* سندين لنفس الطرف في نفس اللحظة ← واحد يستنى التاني (كان deadlock وواحد بيترفض).
* جهاز سلكه اتشال وهو ماسك عدّاد الترقيم ← الباقي بيستنى أقل من مهلة القفل (كان دقيقة كاملة من الرفض).
* الاتصال وقع وقت تثبيت الحفظ ← «راجع القائمة» مش «جرّب تاني» (المستند ممكن يكون اتحفظ فعلاً).
"""
from __future__ import annotations

from dataclasses import replace

import psycopg
import pytest

from app.config.db_errors import describe_db_error
from app.database.db import LOCK_TIMEOUT_MS, Database
from app.services.sales_invoice_service import SalesInvoiceService
from app.services.voucher_service import VoucherService
from perf_tests.trial_wire import Wire
from tests.helpers import run_two_devices
from tests.test_late_document_numbers import second as second_party
from tests.test_late_document_numbers import DOCS, KINDS, document, stocked  # noqa: F401
from tests.test_sales_invoices import data, env, line, qapp  # noqa: F401


@pytest.fixture()
def other(env, base_settings):  # noqa: F811
    db = Database(replace(base_settings, db_name=env["db"].settings.db_name))
    yield db
    db.close()


@pytest.mark.parametrize("kind", ["receipt", "payment"])
@pytest.mark.parametrize("saved", [False, True], ids=["new", "draft"])
def test_two_vouchers_for_the_same_party(env, other, kind, saved):  # noqa: F811
    pair = [VoucherService(kind, env["db"]), VoucherService(kind, other)]
    body = document(env, kind)
    drafts = [svc.save_draft(None, body) if saved else None for svc in pair]
    step = "update_voucher" if saved else "insert_voucher"
    jobs = [(lambda svc=svc, d=d: svc.save_draft(d, body, post=True), svc.repository, step) for svc, d in zip(pair, drafts)]
    assert run_two_devices(*jobs) == ["ok", "ok"]


@pytest.mark.parametrize("kind", ["sale", *KINDS])
def test_counter_is_not_held_by_a_silent_device(stocked, kind):  # noqa: F811
    """وقت قفل عدّاد الترقيم: السيرفر بيفك الجهاز الساكت قبل ما مهلة القفل عند الباقي تخلص، وبعد الحفظ المهلة ترجع."""
    db = stocked["db"]
    svc = SalesInvoiceService(db) if kind == "sale" else DOCS[kind].service(db)
    body = data(stocked, [line(stocked)]) if kind == "sale" else document(stocked, kind)
    seen, real = [], svc.repository.set_status

    def numbering(*args, ex, **kw):
        seen.append(ex.fetch_value("SELECT setting::int FROM pg_settings WHERE name = 'idle_in_transaction_session_timeout'"))
        return real(*args, ex=ex, **kw)

    svc.repository.set_status = numbering
    svc.save_draft(None, body, post=True)
    assert seen and 0 < seen[0] < LOCK_TIMEOUT_MS
    assert db.fetch_value("SHOW idle_in_transaction_session_timeout") == "1min"


def test_others_wait_instead_of_being_refused(stocked, other):  # noqa: F811
    """نفس الحالة بجد: الجهاز الأول أخد الرقم وسكت، والتاني بيحفظ من غير رفض، وفاتورة الأول مش موجودة."""
    first, second = SalesInvoiceService(stocked["db"]), SalesInvoiceService(other)
    real, made = first.repository.set_status, []
    body = data(stocked, [line(stocked, stocked["item2"])], customer_id=second_party(stocked, "customer"))

    def then_silent(*args, **kw):
        value = real(*args, **kw)
        made.append(second.save_draft(None, body, post=True))
        return value

    first.repository.set_status = then_silent
    with pytest.raises(psycopg.OperationalError):
        first.save_draft(None, data(stocked, [line(stocked)]), post=True)
    assert made and other.fetch_value("SELECT count(*) FROM sales.sales_invoices") == 1


@pytest.mark.parametrize("when,saved", [("before", False), ("after", True)])
def test_cut_during_commit_says_check_the_list(env, base_settings, when, saved):  # noqa: F811
    wire = Wire(int(base_settings.db_port), "127.0.0.1", 0)
    db = Database(replace(base_settings, db_name=env["db"].settings.db_name, db_host="127.0.0.1", db_sslmode="disable",
                          db_port=wire.server.getsockname()[1]))
    wire.arm = ("drop", when, b"COMMIT")
    with pytest.raises(psycopg.OperationalError) as err:
        with db.atomic() as tx:
            tx.execute("INSERT INTO inv.warehouses (seq, name_ar) SELECT max(seq) + 1, 'قطع' FROM inv.warehouses")
    assert "راجع القائمة" in describe_db_error(err.value)
    assert bool(env["db"].fetch_value("SELECT count(*) FROM inv.warehouses WHERE name_ar = 'قطع'")) is saved
    assert db.fetch_value("SELECT 1") == 1                     # والجهاز بيكمّل
    db.close()
    wire.server.close()


def test_cut_before_commit_is_a_plain_failure(env, other):  # noqa: F811
    """القطع قبل التثبيت (حتى جوه savepoint) ← أكيد مااتحفظش، فالرسالة العادية."""
    db = env["db"]
    with pytest.raises(psycopg.OperationalError) as err:
        with db.atomic():
            with db.atomic() as tx:
                other.fetch_value("SELECT pg_terminate_backend(%s)", [tx.fetch_value("SELECT pg_backend_pid()")])
    assert "راجع القائمة" not in describe_db_error(err.value)
