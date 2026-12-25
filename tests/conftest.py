"""إعدادات الاختبارات.

اختبارات القاعدة (integration) بتشتغل على **قواعد مؤقتة** بإعدادات ملف الاتصال وبتتمسح في الآخر — عمرها ما
بتلمس DBITEC نفسها. لو مفيش اتصال بتتعمل skip.

**السرعة (2026-12-10 — طلب المستخدم: الاختبارات كانت بتاخد نص ساعة):**
* كل عملية اختبار (worker) بتعمل **قاعدة واحدة** وتشغّل عليها السكريبتات **مرة واحدة**، وتاخد نسخة من البيانات
  الأساسية (schema ``zz_test_seed``). قبل كل اختبار القاعدة **بترجع لأصلها**: TRUNCATE لكل الجداول وترجيع النسخة
  والـ sequences — أسرع بكتير من ``CREATE DATABASE`` + 71 سكريبت + ``DROP DATABASE`` لكل اختبار (والأوامر دي
  كانت بتتزاحم في PostgreSQL لما الاختبارات تشتغل بالتوازي).
* لو اختبار غيّر **هيكل** القاعدة (جدول جديد · trigger اتقفل · دالة اتغيّرت …) بصمة الهيكل بتتغيّر ← القاعدة
  بتتعمل من الأول (الاختبار اللي بعده مابيتأثرش).
* ``migrator.migrate(temp_db)`` في أول الاختبار بقى من غير شغل (كل السكريبتات متنفذة) — زي ما هو.
* الاختبار اللي محتاج **قاعدة فاضية خالص** (سكريبتات جزئية · اختبارات الـ migrator) بيتعلّم
  ``@pytest.mark.empty_db`` ← قاعدة جديدة فاضية زي الأول.
* ``ITEC_TEST_FRESH_DB=1`` = الطريقة القديمة (قاعدة جديدة فاضية لكل اختبار) لو حبينا نقارن.
* بالتوازي: ``pytest -n 8`` (pytest-xdist) — الإعداد الافتراضي في ``pytest.ini``؛ و``-n 0`` = عملية واحدة.
"""

from __future__ import annotations

import os
import uuid
from dataclasses import replace

import psycopg
import pytest

from app.config.settings import get_settings
from app.database.db import Database

SEED = "zz_test_seed"
SYSTEM_SCHEMAS = ("pg_catalog", "information_schema", "pg_toast", SEED)
_FINGERPRINT_SQL = f"""
SELECT md5(string_agg(x, '|' ORDER BY x)) FROM (
  SELECT 'c:' || n.nspname || '.' || c.relname || ':' || c.relkind::text AS x
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname NOT IN {SYSTEM_SCHEMAS} AND n.nspname NOT LIKE 'pg\\_temp%' AND n.nspname NOT LIKE 'pg\\_toast%'
  UNION ALL
  SELECT 'a:' || a.attrelid::regclass::text || '.' || a.attname || ':' || format_type(a.atttypid, a.atttypmod)
         || ':' || a.attnotnull::text
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname NOT IN {SYSTEM_SCHEMAS} AND c.relkind IN ('r', 'v', 'm', 'p') AND a.attnum > 0
     AND NOT a.attisdropped
  UNION ALL
  SELECT 't:' || t.tgrelid::regclass::text || '.' || t.tgname || ':' || t.tgenabled::text
    FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname NOT IN {SYSTEM_SCHEMAS}
  UNION ALL
  SELECT 'f:' || n.nspname || '.' || p.proname || ':' || md5(coalesce(p.prosrc, ''))
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname NOT IN {SYSTEM_SCHEMAS}
  UNION ALL
  SELECT 'k:' || co.conrelid::regclass::text || '.' || co.conname
    FROM pg_constraint co JOIN pg_namespace n ON n.oid = co.connamespace WHERE n.nspname NOT IN {SYSTEM_SCHEMAS}
  UNION ALL
  SELECT 's:' || nspname FROM pg_namespace WHERE nspname NOT IN {SYSTEM_SCHEMAS}
     AND nspname NOT LIKE 'pg\\_temp%' AND nspname NOT LIKE 'pg\\_toast%'
) q
"""


def pytest_configure(config):
    config.addinivalue_line("markers", "empty_db: الاختبار محتاج قاعدة فاضية خالص (من غير السكريبتات)")


@pytest.fixture(scope="session")
def base_settings():
    settings = get_settings()
    try:
        with psycopg.connect(
            host=settings.db_host, port=settings.db_port, dbname="postgres",
            user=settings.db_user, password=settings.db_password, connect_timeout=5,
        ):
            pass
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"مفيش اتصال بـ PostgreSQL للاختبارات: {type(exc).__name__}")
    return settings


def _admin(settings, dbname: str = "postgres") -> dict:
    return dict(host=settings.db_host, port=settings.db_port, dbname=dbname, user=settings.db_user,
                password=settings.db_password, autocommit=True)


def _create(settings, name: str) -> None:
    with psycopg.connect(**_admin(settings)) as conn:
        conn.execute(f'CREATE DATABASE "{name}" ENCODING \'UTF8\' TEMPLATE template0')


def _drop(settings, name: str) -> None:
    with psycopg.connect(**_admin(settings)) as conn:
        conn.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _new_name() -> str:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    return f"itec_test_{worker}_{uuid.uuid4().hex[:8]}"


class ResettableDb:
    """قاعدة واحدة متجهّزة بالسكريبتات للـ worker — بترجع لأصلها قبل كل اختبار."""

    def __init__(self, settings) -> None:
        self.settings = settings
        self.name: str | None = None
        self._build()

    def _build(self) -> None:
        from app.database import migrator

        if self.name:
            self._close()
            _drop(self.settings, self.name)
        self.name = _new_name()
        _create(self.settings, self.name)
        db = Database(replace(self.settings, db_name=self.name))
        try:
            migrator.migrate(db)
        finally:
            db.close()
        with psycopg.connect(**_admin(self.settings, self.name)) as conn:
            self.tables = [tuple(r) for r in conn.execute(
                "SELECT n.nspname, c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                f"WHERE c.relkind = 'r' AND n.nspname NOT IN {SYSTEM_SCHEMAS} "
                "AND n.nspname NOT LIKE 'pg\\_%' ORDER BY 1, 2").fetchall()]
            conn.execute(f'CREATE SCHEMA "{SEED}"')
            self.copies: list[tuple[str, str, str]] = []           # (الجدول، الأعمدة، النسخة)
            for i, (schema, table) in enumerate(self.tables):
                cols = [r[0] for r in conn.execute(
                    "SELECT a.attname FROM pg_attribute a WHERE a.attrelid = %s::regclass AND a.attnum > 0 "
                    "AND NOT a.attisdropped AND a.attgenerated = '' ORDER BY a.attnum",
                    [f'"{schema}"."{table}"']).fetchall()]
                full = f'"{schema}"."{table}"'
                count = conn.execute(f"SELECT count(*) FROM {full}").fetchone()[0]
                if count:
                    col_list = ", ".join(f'"{c}"' for c in cols)
                    copy = f'"{SEED}"."t{i}"'
                    conn.execute(f"CREATE TABLE {copy} AS SELECT {col_list} FROM {full}")
                    self.copies.append((full, col_list, copy))
            self.sequences = conn.execute(
                "SELECT format('%I.%I', schemaname, sequencename), last_value, min_value FROM pg_sequences "
                f"WHERE schemaname NOT IN {SYSTEM_SCHEMAS}").fetchall()
            self.fingerprint = conn.execute(_FINGERPRINT_SQL).fetchone()[0]
        # الترجيع: DELETE (أسرع من TRUNCATE على ويندوز — TRUNCATE بيعمل ملفات جديدة لكل جدول) من غير triggers
        # ولا FK ← نسخة البيانات الأساسية ← الـ sequences — كله transaction واحد.
        parts = ["BEGIN", "SET LOCAL session_replication_role = replica"]
        parts += [f'DELETE FROM "{s}"."{t}"' for s, t in self.tables]
        parts += [f"INSERT INTO {full} ({cols}) OVERRIDING SYSTEM VALUE SELECT {cols} FROM {copy}"
                  for full, cols, copy in self.copies]
        parts += [f"SELECT setval('{seq}', {minimum}, false)" if last is None
                  else f"SELECT setval('{seq}', {last}, true)" for seq, last, minimum in self.sequences]
        parts.append("COMMIT")
        self.reset_sql = ";\n".join(parts)

    def _connection(self) -> psycopg.Connection:
        """اتصال الترجيع بيفضل مفتوح طول الـ session (الاتصال الجديد على ويندوز ~0.13 ثانية)."""
        conn = getattr(self, "_conn", None)
        if conn is None or conn.closed or conn.broken:
            conn = self._conn = psycopg.connect(**_admin(self.settings, self.name))
        return conn

    def _close(self) -> None:
        conn = getattr(self, "_conn", None)
        if conn is not None and not conn.closed:
            conn.close()
        self._conn = None

    def reset(self) -> None:
        """يرجّع البيانات زي ما كانت بعد السكريبتات (ولو الهيكل اتغيّر ← قاعدة جديدة)."""
        conn = self._connection()
        conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                     "WHERE datname = current_database() AND pid <> pg_backend_pid()")
        if conn.execute(_FINGERPRINT_SQL).fetchone()[0] != self.fingerprint:
            self._close()
            self._build()
            return
        conn.execute(self.reset_sql)                     # سكريبت واحد = رحلة واحدة للقاعدة

    def drop(self) -> None:
        self._close()
        if self.name:
            _drop(self.settings, self.name)
            self.name = None


@pytest.fixture(scope="session")
def _worker_db(base_settings):
    holder: dict[str, ResettableDb] = {}
    yield holder
    if "db" in holder:
        holder["db"].drop()


@pytest.fixture()
def temp_db(request, base_settings, _worker_db):
    """قاعدة مؤقتة لكل اختبار: متجهّزة بالسكريبتات (وبيانات الأساس) — أو فاضية خالص بـ ``empty_db``."""
    if request.node.get_closest_marker("empty_db") or os.environ.get("ITEC_TEST_FRESH_DB") == "1":
        name = _new_name()
        _create(base_settings, name)
        db = Database(replace(base_settings, db_name=name))
        try:
            yield db
        finally:
            db.close()
            _drop(base_settings, name)
        return
    holder = _worker_db.get("db")
    if holder is None:
        holder = _worker_db["db"] = ResettableDb(base_settings)
    else:
        holder.reset()
    db = Database(replace(base_settings, db_name=holder.name))
    try:
        yield db
        from tests.helpers import cash_balance_gaps

        # بعد كل اختبار: أي حاجة اترحّلت أو اتلغت فيه سابت رصيد الخزن والبنوك زي دفتر اليومية بالظبط (0087).
        assert not (gaps := cash_balance_gaps(db)), f"رصيد الخزن والبنوك مش زي دفتر اليومية: {gaps}"
    finally:
        db.close()


@pytest.fixture
def remote_reader(env):
    """مستخدم اختبار واتصال مستقل لسحب الصلاحية وسط الإجراء."""
    from app.database.db import Database
    from app.repositories.security_repository import SecurityRepository
    from app.services.auth_service import AuthService
    from app.services.user_service import UserService

    db = env["db"]
    other = Database(db.settings)
    repo = SecurityRepository(other)
    ids = {p["permission_code"]: p["id"] for p in repo.list_permissions()}

    def login(*codes):
        uid = UserService(db).create_user({"username": "reader4"}, "pw")
        for code in codes:
            repo.set_user_permission(uid, ids[code], True)
        assert AuthService(db).login("reader4", "pw").ok

        def revoke(code=None):
            if code:
                repo.set_user_permission(uid, ids[code], False)
            else:
                other.execute("UPDATE sec.app_users SET is_active=false WHERE id=%s", [uid])

        return revoke

    try:
        yield login
    finally:
        other.close()
