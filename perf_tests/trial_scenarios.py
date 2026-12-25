"""تجهيز القاعدة التجريبية، والتجارب على 20 جهاز وهمي (بينده عليه ``trial_server.py`` بعد ما يجهّز البيئة).

بعد كل تجربة ``check``: أرقام كل نوع من غير فجوات ولا تكرار · القيود متوازنة · الخزن = دفتر اليومية · المخزن = مجموع الحركات ·
كل مستند البرنامج قال عليه «اتحفظ» موجود ومترحّل، وسطره في السجل باسم مستخدم الجهاز نفسه.
"""
from __future__ import annotations

import contextlib
import copy
import datetime as dt
import io
import json
import random
import re
import subprocess
import time
import uuid
from collections import Counter, defaultdict
from dataclasses import replace

import trial_server as ts
import common                                         # noqa: I001
import check_network as net
import verify

RESULTS = ts.HERE / "results" / "trial_server.json"
KINDS = {"sale": 40, "purchase": 15, "receipt": 17, "payment": 9, "expense_many": 8, "expense": 4, "transfer": 7}
MONEY = "5000000"
RESERVED = 12                                         # أصناف من غير رصيد لتجربة «آخر كمية»


# ---- التجهيز --------------------------------------------------------------------
def prepare() -> None:
    import gen_data
    import psycopg
    from psycopg import sql

    from app.services.startup_service import prepare_database
    with psycopg.connect(**admin_kwargs(), autocommit=True) as conn:
        conn.execute(f'CREATE DATABASE "{ts.DB_NAME}" ENCODING \'UTF8\' TEMPLATE template0')
    db = ts.maintenance_db()
    began = time.perf_counter()
    ready = prepare_database(db)                      # نفس مسار فتح البرنامج على جهاز الصيانة
    assert ready.ok, ready.message
    print(f"القاعدة على سكريبت {ready.schema_version} في {time.perf_counter() - began:.0f} ث", flush=True)
    s = db.settings
    subprocess.run([ts.BIN / "psql", "-X", "-q", "-w", "-v", f"runtime_role={ts.STATION}", "-f",
                    ts.REPO / "deploy/runtime_role.sql"], check=True, stdout=subprocess.DEVNULL,
                   env={**ts.child_env(ts.MAINTENANCE), "PGHOST": s.db_host, "PGPORT": str(s.db_port), "PGUSER": s.db_user,
                        "PGPASSWORD": s.db_password, "PGDATABASE": ts.DB_NAME})
    conn = db.connection()
    word = conn.pgconn.encrypt_password(ts.secret(ts.STATION).encode(), ts.STATION.encode(), b"scram-sha-256").decode()
    db.execute(sql.SQL("ALTER ROLE {} LOGIN PASSWORD {}").format(sql.Identifier(ts.STATION), sql.Literal(word)))
    common.login_admin(db)
    users(db)
    gen_data.STAGES[9] = {"target": 0, "customers": 450, "suppliers": 320, "items": 3000}
    gen_data.STATE = ts.ROOT / "state"
    gen_data.START = dt.date(2025, 1, 1)
    gen_data.setup_master(db, 9, random.Random(9))
    gen_data.ensure_branches(db, 6)
    ctx = net.context(db)
    for n, (kind, source) in enumerate(ctx["sources"]):   # رصيد افتتاحي للخزن عشان المصروفات (من غير «من غير رصيد»)
        data = net.job(ctx, "receipt", n, 1)
        data.update(voucher_date=dt.date(2026, 1, 2), amount=MONEY, source_kind=kind, treasury_id=None, bank_account_id=None)
        data["treasury_id" if kind == "treasury" else "bank_account_id"] = source
        net.DOCS["receipt"].open(db).save_draft(None, data, post=True)
    history(db)
    check(db, [], "التجهيز")
    db.close()


def admin_kwargs() -> dict:
    """اتصال الصيانة على ``postgres`` (إنشاء قاعدة بس)."""
    return common._real_kwargs(common.db_module.Database(replace(common.TEST_SETTINGS, db_name="postgres")))


def users(db) -> None:                                # noqa: ANN001
    """مجموعة موظفين (كل الشاشات من غير «من غير رصيد» ولا إدارة النظام) ومستخدم لكل جهاز."""
    from app.services import permission_registry as reg
    from app.services.permission_service import PermissionService
    from app.services.user_service import UserService
    perms = db.fetch_all("SELECT id, permission_code, action_code, module_code FROM sec.permissions WHERE is_active")
    allowed = {p["id"]: True for p in perms if p["module_code"] != "sys" and p["action_code"] != "negative"
               and p["action_code"] not in reg.PASSWORD_ACTIONS}
    role = PermissionService(db).save_role(None, {"role_code": "STAFF", "role_name_ar": "موظفين"}, allowed)
    for n in range(1, ts.DEVICES + 1):
        UserService(db).create_user({"username": f"dev{n:02}", "full_name": f"موظف جهاز {n}", "role_id": role},
                                    ts.secret(f"dev{n:02}"))


def history(db) -> None:                              # noqa: ANN001
    """بضاعة لكل الأصناف بسعرين تكلفة، وبعدها حوالي 8 آلاف مستند على شهور السنة (حجم العميل تقريباً) — 10 أجهزة."""
    items = [r["id"] for r in db.fetch_all("SELECT id FROM inv.items WHERE is_active ORDER BY id")][:-RESERVED]
    ctx = net.context(db)
    warehouse = db.fetch_value("SELECT id FROM inv.warehouses WHERE is_default")
    buys = []
    for cost in ("80", "95"):
        for k in range(0, len(items), 15):
            data = net.job({**ctx, "items": [{"item_id": 0, "warehouse_id": warehouse, "layer_cost": None}]}, "purchase", k, 1)
            lines = [{**data["lines"][0], "item_id": i, "qty": "1000", "unit_price": cost} for i in items[k:k + 15]]
            buys.append(work("purchase", {**data, "lines": lines, "invoice_date": dt.date(2026, 1, 3)}))
    office = ts.Office(10, 0)
    try:
        assert all(x["value"]["ok"] for x in office.login())
        spread(office, buys)
        ctx = net.context(db)
        rng, jobs = random.Random(5), []
        for n in range(8000):
            kind = rng.choices(list(KINDS), KINDS.values())[0]
            jobs.append(work(kind, net.job(ctx, kind, n, 1, qty=str(rng.randint(1, 4)))))
            day = dt.date(2026, 1, 5) + dt.timedelta(days=n * 340 // 8000)
            jobs[-1]["data"].update({k: day for k in jobs[-1]["data"] if k.endswith("_date")})
        spread(office, jobs)
    finally:
        office.stop()
    db.execute("VACUUM ANALYZE")


def spread(office, jobs: list[dict]) -> None:         # noqa: ANN001
    count, began = len(office.devices), time.perf_counter()
    got = office.each(lambda d: d.ask("mix", jobs=jobs[d.n - 1::count], until=time.time() + 3600, seed=d.n, ctx={}))
    errors = [x for g in got for x in g if "error" in x]
    print(f"{len(jobs):,} مستند في {time.perf_counter() - began:.0f} ث · مرفوض {len(errors)} "
          f"{Counter(e['message'][:110] for e in errors).most_common(3)}", flush=True)


# ---- شغل الأجهزة -------------------------------------------------------------------
def work(kind: str, data: dict) -> dict:
    """حفظة واحدة لجهاز، وفي بيانها علامة مابتتكررش."""
    token = "T" + uuid.uuid4().hex[:12]
    return {"kind": kind, "service": net.DOCS[kind].service, "token": token, "data": {**data, "description": token}}


def day_jobs(ctx: dict, seed: int, count: int = 400) -> list[dict]:
    """شغل جهاز: كل الأنواع، وربع المستندات على 40 صنف «ماشيين» مشتركين بين الأجهزة، ومع فاتورة من كل 12 مرتجع."""
    rng, jobs = random.Random(seed), []
    hot = {**ctx, "items": ctx["items"][:40]}
    for _ in range(count):
        kind = rng.choices(list(KINDS), KINDS.values())[0]
        n = rng.randrange(10 ** 6)
        jobs.append(work(kind, net.job(hot if rng.random() < .25 else ctx, kind, n, 1)))
        if kind in ("sale", "purchase") and rng.random() < 1 / 12:
            jobs[-1]["then_return"] = back(ctx, kind, jobs[-1]["data"])
    return jobs


def back(ctx: dict, kind: str, sold: dict) -> dict:
    name = "sale_return" if kind == "sale" else "purchase_return"
    party = "customer_id" if kind == "sale" else "supplier_id"
    return work(name, {"return_date": net.DAY, "warehouse_id": sold["warehouse_id"], "currency_code": "EGP",
                       party: sold[party], "reason_id": ctx["reasons"][name]})


def mix(office, ctx: dict, seconds: float, *, pause=None, share: float = .25, devices=None, at: float = 0):  # noqa: ANN001, ANN201
    """شغل مختلط على الأجهزة ← نتيجة كل جهاز بالترتيب."""
    seed, at = random.randrange(10 ** 9), at or time.time() + 1
    small = {"customers": ctx["customers"], "items": [i["item_id"] for i in ctx["items"][:300]]}
    devices = devices or office.devices
    loads = {d.n: day_jobs(ctx, seed + d.n) for d in devices}
    return office.each(lambda d: [{**x, "device": d.user} for x in d.ask(
        "mix", jobs=loads[d.n], until=at + seconds, seed=seed + d.n, ctx=small, read_share=share, pause=pause, at=at)], devices)


def summary(rows: list[dict]) -> dict:
    """أوقات ومرفوضات كل نوع."""
    by, out = defaultdict(list), {}
    for r in rows:
        by[net.DOCS[r["op"]].name if r["op"] in net.DOCS else r["op"]].append(r)
    for name, group in sorted(by.items(), key=lambda x: -len(x[1])):
        good = sorted(r["ms"] for r in group if "error" not in r)
        out[name] = {"count": len(group), "failed": len(group) - len(good),
                     **({"avg_ms": round(sum(good) / len(good)), "p95_ms": round(good[int(len(good) * .95) - 1]),
                         "max_ms": round(good[-1])} if good else {})}
    return out


def errors_of(rows: list[dict]) -> dict:
    return dict(Counter(plain(r["message"])[:150] for r in rows if "error" in r).most_common(8))


def plain(message: str) -> str:
    """رسالة البرنامج في سطر، من غير اسم الجهاز والمستخدم والوقت."""
    return re.sub(r" \(\u2066.*?\)", "", " ".join(message.split("\nالجهاز:")[0].split()))


# ---- الفحص بعد كل تجربة -----------------------------------------------------------
def check(db, rows: list[dict], name: str) -> dict:   # noqa: ANN001
    """سلامة القاعدة كلها + كل مستند في ``rows`` حالته في القاعدة زي ما الجهاز عرف."""
    bad, text = [], io.StringIO()
    with contextlib.redirect_stdout(text):
        net.numbers(db)
        net.cash_balances(db)
    bad += [ln for ln in text.getvalue().splitlines() if "❌" in ln]
    bad += [f"{label}: {got}" for label, query, want in verify.CHECKS if "مسودات" not in label
            and (got := db.fetch_value(query)) != want]
    layers = db.fetch_value(
        "SELECT count(*) FROM (SELECT item_id, warehouse_id, stock_kind, sum(qty) AS q FROM inv.stock_layers GROUP BY 1, 2, 3) s "
        "FULL JOIN (SELECT b.* FROM inv.stock_balances b JOIN inv.warehouses w ON w.id = b.warehouse_id AND NOT w.is_virtual) b "
        "USING (item_id, warehouse_id, stock_kind) WHERE coalesce(s.q, 0) <> coalesce(b.qty, 0)")
    bad += [f"أسعار التكلفة ≠ الرصيد: {layers}"] if layers else []
    docs = [r for r in rows if r.get("token")]
    lost, unknown, wrong_user, half = [], [], [], []
    for kind in {r["kind"] for r in docs}:
        doc = net.DOCS[kind]
        mine = {r["token"]: r for r in docs if r["kind"] == kind}
        saved = {r["description"]: r for r in db.fetch_all(
            f"SELECT v.id, v.description, v.status, v.{doc.no} AS no, (SELECT array_agg(DISTINCT a.username) FROM sec.audit_log a "
            f"WHERE a.entity = '{doc.table}' AND a.entity_id = v.id::text) AS who, "
            f"(SELECT count(*) FROM acc.journal_entries e WHERE e.source_type = '{doc.counter}' AND e.source_id = v.id "
            f"AND e.status = 'posted') AS entries FROM {doc.table} v WHERE v.description = ANY(%s)", [list(mine)])}
        for token, r in mine.items():
            row = saved.get(token)
            if "error" not in r:
                if row is None or row["status"] != "posted" or row["id"] != r["id"]:
                    lost.append(r)
                elif row["who"] != [r["device"]]:
                    wrong_user.append((r["device"], row["who"]))
            elif row is not None:
                unknown.append(r)
            if row is not None and (not row["no"] or not row["entries"] and kind != "transfer"):
                half.append(r)
    bad += [f"قال اتحفظ ومش موجود: {len(lost)}"] if lost else []
    bad += [f"مستند ناقص: {len(half)}"] if half else []
    bad += [f"السجل باسم غلط: {wrong_user[:3]}"] if wrong_user else []
    out = {"ok": not bad, "problems": bad, "saved": sum("error" not in r for r in docs),
           "refused": sum("error" in r for r in docs), "saved_but_told_failed": len(unknown)}
    print(f"{'✅' if not bad else '❌'} فحص بعد {name}: محفوظ {out['saved']} · مرفوض {out['refused']} · اتحفظ والجهاز قال «اتقطع» "
          f"{len(unknown)} {bad}", flush=True)
    return out


def flat(got: list[list[dict]]) -> list[dict]:
    return [r for g in got for r in g]


# ---- التجارب --------------------------------------------------------------------
def t_open(db, office, ctx) -> dict:                  # noqa: ANN001
    """20 جهاز يفتحوا ويدخلوا في نفس اللحظة."""
    got = office.login()
    fails = [g for g in got if "error" in g or not g["value"]["ok"]]
    ms = sorted(g["ms"] for g in got)
    connections = db.fetch_value("SELECT count(*) FROM pg_stat_activity WHERE usename = %s", [ts.STATION])
    return {"devices": len(got), "failed": len(fails), "messages": [str(f)[:200] for f in fails[:3]],
            "avg_ms": round(sum(ms) / len(ms)), "max_ms": round(ms[-1]), "connections": connections}


def t_pressure(db, office, ctx) -> dict:              # noqa: ANN001
    """شغل مختلط من غير أي وقفة (أصعب بكتير من الحقيقي)."""
    return mixed(db, office, ctx, "الضغط", 40, None)


def t_day(db, office, ctx) -> dict:                   # noqa: ANN001
    """شغل مختلط بوقفات موظف سريع (2 لـ 6 ثواني بين كل عمليتين)."""
    return mixed(db, office, ctx, "يوم الشغل", 50, (2, 6))


def mixed(db, office, ctx, name: str, seconds: int, pause) -> dict:       # noqa: ANN001
    before = db.fetch_value("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()")
    rows = flat(mix(office, ctx, seconds, pause=pause))
    done = sum(1 for r in rows if r.get("token") and "error" not in r)
    time.sleep(1)
    return {"seconds": seconds, "docs_per_minute": round(done * 60 / seconds), "kinds": summary(rows), "errors": errors_of(rows),
            "deadlocks": db.fetch_value("SELECT deadlocks FROM pg_stat_database WHERE datname = current_database()") - before,
            "connections": db.fetch_value("SELECT count(*) FROM pg_stat_activity WHERE usename = %s", [ts.STATION]),
            "check": check(db, rows, name)}


def t_same_draft(db, office, ctx) -> dict:            # noqa: ANN001
    """20 جهاز فاتحين نفس المسودة وبيحفظوا تعديلهم في نفس اللحظة، 5 مرات."""
    svc, rounds, rows = net.DOCS["sale"].open(db), [], []
    for n in range(5):
        data = net.job(ctx, "sale", n, 1)
        draft = svc.save_draft(None, data)
        version = svc.get_invoice(draft)["row_version"]
        at = time.time() + 1
        jobs = {d.n: {**work("sale", data), "id": draft, "version": version, "post": False} for d in office.devices}
        got = office.each(lambda d: {**d.ask("edit", job=jobs[d.n], at=at), "device": d.user})
        won = [g for g in got if "error" not in g]
        now = svc.get_invoice(draft)
        assert len(won) != 1 or now["description"] == won[0]["token"]
        rounds.append(len(won))
        rows += got
        svc.delete_invoice(draft)
    return {"winners_each_round": rounds, "ok": rounds == [1] * 5, "messages": errors_of(rows),
            "longest_wait_ms": round(max(r["ms"] for r in rows)), "check": check(db, [], "نفس المسودة")}


def t_last_qty(db, office, ctx) -> dict:              # noqa: ANN001
    """صنف فاضل منه 5 حتت، و20 جهاز كل واحد بيبيع حتة في نفس اللحظة، 5 مرات بأصناف مختلفة."""
    fresh = db.fetch_all("SELECT i.id FROM inv.items i WHERE i.is_active AND NOT EXISTS (SELECT 1 FROM inv.stock_movements m "
                         "WHERE m.item_id = i.id) ORDER BY i.id LIMIT 5")
    warehouse, rounds, rows = ctx["items"][0]["warehouse_id"], [], []
    for n, item in enumerate(fresh):
        one = {"item_id": item["id"], "warehouse_id": warehouse, "layer_cost": "100"}
        buy = net.job({**ctx, "items": [one]}, "purchase", n, 1, qty="5")
        net.DOCS["purchase"].open(db).save_draft(None, {**buy, "lines": buy["lines"][:1]}, post=True)
        jobs = {}
        for d in office.devices:
            sale = net.job({**ctx, "items": [one]}, "sale", d.n, 1)
            jobs[d.n] = work("sale", {**sale, "lines": sale["lines"][:1]})
        at = time.time() + 1
        rows += (got := office.each(lambda d: {**d.ask("edit", job=jobs[d.n], at=at), "device": d.user}))
        left = db.fetch_value("SELECT sum(qty) FROM inv.stock_movements WHERE item_id = %s AND warehouse_id = %s", [item["id"], warehouse])
        rounds.append((sum("error" not in g for g in got), float(left)))
    return {"sold_and_left": rounds, "ok": rounds == [(5, 0.0)] * 5, "messages": errors_of(rows),
            "check": check(db, rows, "آخر كمية")}


def victim_save(office, ctx, device, arm: str, *, plug_after: float | None = None, drop: bool = True) -> dict:    # noqa: ANN001
    """جهاز بيحفظ فاتورة وسلكه بيتقطع عند الأمر المطلوب، وبعدها نفس البروسيس بيكمّل شغل لوحده."""
    device.ask("close")                               # اتصال جديد ← نص الأوامر ظاهر على السلك (من غير prepared)
    device.wire.say(f"arm {arm}")
    first = work("sale", net.job(ctx, "sale", random.randrange(10 ** 6), 1))
    saving = office.pool.submit(device.ask, "edit", job=first)
    if plug_after is not None:
        while not float(device.wire.say("fired")):
            time.sleep(0.05)
        time.sleep(plug_after)
        if drop:                                      # الجهاز رجع للشبكة والاتصال القديم مات
            device.wire.say("drop")
        device.wire.say("unmute")
    out = {**saving.result(150), "device": device.user, "fired": float(device.wire.say("fired"))}
    again = work("sale", net.job(ctx, "sale", random.randrange(10 ** 6), 1))
    return {"first": out, "next": {**device.ask("edit", job=again), "device": device.user}}


def t_cut(db, office, ctx) -> dict:                   # noqa: ANN001
    """قطع الشبكة عن جهاز في نص الحفظ: الاتصال اتقفل، أو السلك اتشال شوية ورجع."""
    cases = {
        "الاتصال اتقفل قبل الترقيم": ("drop before UPDATE sales.sales_invoices SET status", {}),
        "الاتصال اتقفل بعد الترقيم وقبل آخر الحفظ": ("drop after UPDATE sales.sales_invoices SET status", {}),
        "الاتصال اتقفل قبل أمر التثبيت": ("drop before COMMIT", {}),
        "الاتصال اتقفل بعد التثبيت والرد ماوصلش": ("drop after COMMIT", {}),
        "السلك اتشال 3 ثواني ورجع": ("mute after UPDATE sales.sales_invoices SET status", {"plug_after": 3, "drop": False}),
    }
    out, rows = {}, []
    for (name, (arm, options)), device in zip(cases.items(), office.devices):
        got = victim_save(office, ctx, device, arm, **options)
        time.sleep(0.5)
        first = got["first"]
        real = db.fetch_value("SELECT status FROM sales.sales_invoices WHERE description = %s", [first["token"]])
        out[name] = {"device_said": "اتحفظ" if "error" not in first else " ".join(first["message"].split())[:200],
                     "in_db": real or "مش موجود", "next_save": "اتحفظ" if "error" not in got["next"] else got["next"]["message"],
                     "fired": bool(first["fired"])}
        rows += [first, got["next"]]
    return {"cases": out, "check": check(db, rows, "قطع الاتصال")}


def t_pulled(db, office, ctx) -> dict:                # noqa: ANN001
    """السلك اتشال من جهاز وهو ماسك عدّاد الفواتير، والـ 19 التانيين بيبيعوا. لحد إمتى بيستنوا؟"""
    victim, others = office.devices[0], office.devices[1:]
    sales = {d.n: [work("sale", net.job(ctx, "sale", random.randrange(10 ** 6), 1)) for _ in range(300)] for d in others}
    began = time.time() + 1
    working = [office.pool.submit(lambda d=d: [{**x, "device": d.user} for x in d.ask(
        "mix", jobs=sales[d.n], until=began + 30, seed=d.n, ctx={}, pause=(0.5, 1.5), at=began)]) for d in others]
    time.sleep(6)
    got = victim_save(office, ctx, victim, "mute after UPDATE sales.sales_invoices SET status", plug_after=12)
    rows = flat([w.result(150) for w in working])
    cut = got["first"]["fired"]
    after = [r for r in rows if r["at"] + r["ms"] / 1000 > cut]
    good = sorted(r["at"] + r["ms"] / 1000 for r in after if "error" not in r)
    blocked = [r for r in after if "error" in r]
    return {"blocked_seconds": round(good[0] - cut, 1) if good else None, "refused": len(blocked),
            "devices_refused": len({r["device"] for r in blocked}), "messages": errors_of(rows),
            "victim_said": " ".join(got["first"].get("message", "اتحفظ").split())[:200],
            "victim_next": "اتحفظ" if "error" not in got["next"] else got["next"]["message"],
            "check": check(db, [*rows, got["first"], got["next"]], "السلك اتشال")}


def t_restart_fast(db, office, ctx) -> dict:          # noqa: ANN001
    """ريستارت عادي للسيرفر والأجهزة شغالة."""
    return restarted(db, office, ctx, "fast")


def t_restart_crash(db, office, ctx) -> dict:         # noqa: ANN001
    """السيرفر وقف فجأة (زي قطع الكهربا على PostgreSQL) والأجهزة شغالة."""
    return restarted(db, office, ctx, "immediate")


def restarted(db, office, ctx, mode: str) -> dict:    # noqa: ANN001
    at = time.time() + 1
    working = office.pool.submit(mix, office, ctx, 32, share=.2, at=at)
    time.sleep(10)
    stop = time.time()
    took = ts.control("restart", mode)
    rows = flat(working.result(200))
    ends = sorted(r["at"] + r["ms"] / 1000 for r in rows if "error" not in r)
    first = {}
    for r in rows:                                    # أول نجاح لكل جهاز بعد الريستارت
        end = r["at"] + r["ms"] / 1000
        if "error" not in r and end > stop + took:
            first[r["device"]] = min(end, first.get(r["device"], end))
    db.close()
    return {"mode": mode, "restart_seconds": round(took, 1), "back_devices": len(first),
            "gap_seconds": round(min(e for e in ends if e > stop + took) - max(e for e in ends if e <= stop + 0.5), 1),
            "last_device_back_seconds": round(max(first.values()) - stop, 1) if first else None,
            "messages": errors_of(rows), "check": check(db, rows, f"ريستارت {mode}")}


def t_security(db, office, ctx) -> dict:              # noqa: ANN001
    """مين بيترفض، وحساب الأجهزة مايقدرش يعمل إيه."""
    import psycopg

    from app.config.db_errors import describe_connection_error
    station = {"user": ts.STATION, "password": ts.secret(ts.STATION), "dbname": ts.DB_NAME}
    owner = {"user": "postgres", "password": ts.secret("postgres"), "dbname": ts.DB_NAME}
    inside, outside = "127.0.0.70", "127.0.0.200"
    tries = {"جهاز من الشبكة": (inside, station, True), "جهاز برّه الشبكة": (outside, station, False),
             "كلمة سر غلط": (inside, {**station, "password": "wrong"}, False),
             "حساب المدير من جهاز موظف": (inside, owner, False),
             "حساب الأجهزة على قاعدة تانية": (inside, {**station, "dbname": "postgres"}, False)}
    out, wrong = {}, []
    for name, (source, who, allowed) in tries.items():
        wire = ts.Process("wire_security", [ts.HERE / "trial_wire.py", ts.PORT, source, 0], ts.MAINTENANCE)
        try:
            psycopg.connect(host="127.0.0.1", port=int(wire.line()), connect_timeout=5, **who).close()
            got = "دخل"
        except psycopg.OperationalError as exc:
            got = " ".join(describe_connection_error(exc, password=who["password"]).split())[:220]
        wire.stop()
        out[name] = got
        wrong += [name] if (got == "دخل") != allowed else []
    from app.database.db import Database
    settings = replace(db.settings, db_user=ts.STATION, db_password=station["password"], db_host="127.0.0.1", runtime_only=True)
    wire = ts.Process("wire_security", [ts.HERE / "trial_wire.py", ts.PORT, inside, 0], ts.MAINTENANCE)
    limited = Database(replace(settings, db_port=int(wire.line())))
    for name, query in {
        "إنشاء جدول": "CREATE TABLE core.forbidden (id int)", "مسح جدول": "DROP TABLE sales.sales_invoices",
        "تعديل هيكل": "ALTER TABLE acc.journal_lines ADD COLUMN x int", "مسح السجل": "DELETE FROM sec.audit_log",
        "تعديل السجل": "UPDATE sec.audit_log SET username = 'x'", "تفريغ القيود": "TRUNCATE acc.journal_lines CASCADE",
        "تعطيل الحماية": "ALTER TABLE acc.journal_lines DISABLE TRIGGER USER",
        "تعديل سجل السكريبتات": "DELETE FROM core.schema_migrations", "إنشاء حساب": "CREATE ROLE hacker SUPERUSER",
        "قراية ملفات السيرفر": "SELECT pg_read_file('postgresql.conf')"}.items():
        try:
            limited.execute(query)
            out[name] = "نجح"
            wrong.append(name)
        except psycopg.errors.InsufficientPrivilege:
            out[name] = "اترفض"
    limited.close()
    wire.stop()
    return {"tries": out, "unexpected": wrong, "ok": not wrong}


def t_backup(db, office, ctx) -> dict:                # noqa: ANN001
    """نسخة السيرفر (``app/server_backup.py``) والأجهزة شغالة، وترجع على قاعدة تانية وتتفحص."""
    from app.services import server_backup
    settings, vault, target = common.TEST_SETTINGS, ts.ROOT / f"vault{int(time.time())}", "itec_test_restore_trial"
    server_backup.initialize(vault, settings, ts.DB_NAME)
    at = time.time() + 1
    working = office.pool.submit(mix, office, ctx, 24, share=.2, at=at)
    time.sleep(10)
    began = time.time()
    path = server_backup.run(vault, settings, ts.DB_NAME)
    took = time.time() - began
    rows = flat(working.result(120))
    during = [r for r in rows if began <= r["at"] <= began + took and r.get("token")]
    base = [r for r in rows if r["at"] < began - 1 and r.get("token")]
    began = time.perf_counter()
    guard, common.db_module.Database.connect_kwargs = common.db_module.Database.connect_kwargs, common._real_kwargs
    try:                                              # الاسترجاع بيتصل بـ postgres على نفس السيرفر التجريبي
        proof = server_backup.drill(vault, replace(settings, db_name="postgres"), ts.DB_NAME, target)
    finally:
        common.db_module.Database.connect_kwargs = guard
    restore = time.perf_counter() - began
    real_name, common.TEST_DB = common.TEST_DB, target
    copy_db = common.db_module.Database(replace(settings, db_name=target))
    try:
        restored = check(copy_db, [], "استرجاع النسخة")
        counts = copy_db.fetch_value("SELECT count(*) FROM sales.sales_invoices WHERE status = 'posted'")
    finally:
        copy_db.close()
        common.TEST_DB = real_name
        import psycopg
        with psycopg.connect(**admin_kwargs(), autocommit=True) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{target}"')
    return {"backup_seconds": round(took, 1), "size_mb": round(path.stat().st_size / 1e6), "restore_seconds": round(restore, 1),
            "verified": proof["verified"], "sales_in_copy": counts, "saves_before": summary(base), "saves_during": summary(during),
            "errors": errors_of(rows), "restored_check": restored, "check": check(db, rows, "النسخة الاحتياطية")}


def t_ui(db, office, ctx) -> dict:                    # noqa: ANN001
    """البرنامج بواجهته الحقيقية على جهازين: شاشات بتتفتح، والسيرفر يعمل ريستارت، والشاشات تفتح تاني من غير قفل البرنامج."""
    two, targets = office.devices[:2], ["sales_invoices", "customers", "customer_statement", "daily_summary"]
    out = {"first": office.each(lambda d: d.ask("ui", targets=targets), two)}
    ts.control("restart", "fast")
    out["after_restart"] = office.each(lambda d: d.ask("ui", targets=targets, shot=str(ts.ROOT / f"ui_{d.user}.png")), two)
    db.close()
    return out


ORDER = {f.__name__[2:]: f for f in (t_open, t_pressure, t_day, t_same_draft, t_last_qty, t_cut, t_pulled, t_restart_fast,
                                     t_restart_crash, t_security, t_backup, t_ui)}


def run(names: list[str]) -> None:
    db = ts.maintenance_db()
    common.login_admin(db)
    results = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.is_file() else {}
    office = ts.Office()
    try:
        if names and "open" not in names:
            bad = [g for g in office.login() if "error" in g or not g["value"]["ok"]]
            assert not bad, bad[:2]
        for name in names or ORDER:
            print(f"\n== {name}: {ORDER[name].__doc__}", flush=True)
            ctx = net.context(db)
            results[name] = ORDER[name](db, office, copy.deepcopy(ctx))
            print(json.dumps(results[name], ensure_ascii=False, default=str), flush=True)
            RESULTS.write_text(json.dumps(results, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    finally:
        office.stop()
        db.close()
