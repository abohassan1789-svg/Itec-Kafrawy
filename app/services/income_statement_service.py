"""«📊 قائمة الدخل» — المرحلة 12 «التقارير» (أول القوائم المالية — النموذج 1 «القايمة الكلاسيكية (عمود واحد + النسبة)»،
اختيار المستخدم وقراراته 2026-12-13).

```
الإيرادات            المبيعات (41) · مردودات المبيعات (42)          ← صافي المبيعات
تكلفة المبيعات       (51)                                          ← مجمل الربح
المصروفات التشغيلية  العمومية والإدارية (52) · البيع والتوزيع (53)   ← ربح التشغيل
إيرادات ومصروفات أخرى  إيرادات أخرى (43) · تمويلية وأخرى (54 · 55)  ← صافي الربح (قبل الضرايب)
[ضريبة الدخل ← صافي الربح بعد الضرايب]   (لو فيه حساب بدور «ضريبة الدخل» واتقيّد عليه بس)
```
* **الأقسام من الدليل مش من أكواد ثابتة** (الدليل ممكن يتغيّر): كل حساب فرعي بيروح القسم بتاع **تصنيفه**
  (``classification``: ``operating_rev`` / ``returns`` ← الإيرادات · ``cogs`` ← التكلفة · ``operating_exp`` ←
  التشغيلية · ``other_rev`` / ``finance_exp`` / ``other_exp`` ← الأخرى) و**المجموعة** = الحساب الرئيسي بتاعه في المستوى
  التاني (41 · 42 · 51 · 52 …) — والحساب اللي دوره ``income_tax`` (``0073``) بيطلع لوحده في الآخر.
* **فروق العملة**: المحققة (الدور / المفتاح الافتراضي ``fx_gain`` · ``fx_loss``) وغير المحققة (``fx_unreal_gain`` ·
  ``fx_unreal_loss`` — إعادة التقييم 10ب) **سطرين جنب بعض** جوه مجموعتهم + شريط بصافي كل نوع والصافي الكلي.
* **المبلغ بإشارة الأثر على الربح** (دائن − مدين): الإيراد موجب والمصروف والمردودات بالسالب (بتتعرض بين قوسين) ·
  النسبة = من صافي المبيعات.
* **كله من دفتر اليومية**: القيود المرحّلة بس و**من غير قيد إقفال السنة** ← **صافي الربح = ميزان المراجعة** لنفس الفترة
  (صافي حركة حسابات الإيرادات والمصروفات) · فلاتر **مركز التكلفة** (المركز وكل اللي تحته) و**أمر التوريد** على السطور.
* بيفتح على **من أول السنة المالية لحد آخر الشهر ده** · مستوى التفصيل: 1 الأقسام · 2 الحسابات الرئيسية (الافتراضي —
  ▸ بيفتح الفرعي) · 3 كل الحسابات · الحسابات اللي مالهاش حركة في الفترة مابتظهرش.
* **الشبكة:** قراية بس من غير قفل · SUM واحد لكل حساب · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY).
* صلاحيات لوحدها: ``rep.income_statement.view`` · ``.export`` — في «📈 التقارير ← 📑 القوائم المالية».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.income_statement_repository import IncomeStatementRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService

PERM = "rep.income_statement"
ZERO = Decimal("0")
CENT = Decimal("0.005")
LEVELS = {1: "الأقسام", 2: "الحسابات الرئيسية", 3: "كل الحسابات"}
DEFAULT_LEVEL = 2
# القسم: (المفتاح، العنوان، المجموع اللي بعده، كلام المجموع)
SECTIONS = (("rev", "الإيرادات", "ns", "صافي المبيعات"),
            ("cogs", "تكلفة المبيعات", "gp", "مجمل الربح"),
            ("opex", "المصروفات التشغيلية", "op", "ربح التشغيل"),
            ("other", "إيرادات ومصروفات أخرى", "np", "صافي الربح (قبل الضرايب)"))
SECTION_TOTALS = {"rev": "صافي المبيعات", "cogs": "تكلفة المبيعات", "opex": "المصروفات التشغيلية",
                  "other": "إيرادات ومصروفات أخرى (بالصافي)", "tax": "ضريبة الدخل"}
CLASS_SECTION = {"operating_rev": "rev", "returns": "rev", "cogs": "cogs", "operating_exp": "opex",
                 "other_rev": "other", "finance_exp": "other", "other_exp": "other"}
TAX_ROLE = "income_tax"
FX_REAL = {"fx_gain", "fx_loss"}
FX_UNREAL = {"fx_unreal_gain", "fx_unreal_loss"}
FX_NAMES = {"real": "المحققة", "unreal": "غير المحققة (إعادة التقييم)"}


def end_of_month(d: dt.date) -> dt.date:
    nxt = d.replace(year=d.year + 1, month=1, day=1) if d.month == 12 else d.replace(month=d.month + 1, day=1)
    return nxt - dt.timedelta(days=1)


def pct(value: Decimal | None, base: Decimal) -> Decimal | None:
    """النسبة من صافي المبيعات (``None`` لو صافي المبيعات صفر)."""
    if value is None or abs(base) < CENT:
        return None
    return (Decimal(value) / base * 100).quantize(Decimal("0.1"))


class IncomeStatementService:
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: IncomeStatementRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or IncomeStatementRepository(self.db)

    # ---- الاختيارات --------------------------------------------------------------
    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def cost_centers(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.cost_centers()

    def projects(self) -> list[dict[str, Any]]:
        self._view()
        return self.repository.projects()

    def year_start(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["start_date"] if year else d.replace(month=1, day=1)

    def year_end(self, d: dt.date) -> dt.date:
        year = self.repository.year_for(d)
        return year["end_date"] if year else d.replace(month=12, day=31)

    def default_period(self, today: dt.date | None = None) -> tuple[dt.date, dt.date]:
        """من أول السنة المالية لحد آخر الشهر ده (قرار المستخدم 2026-12-13)."""
        today = today or dt.date.today()
        return self.year_start(today), end_of_month(today)

    # ---- القايمة -----------------------------------------------------------------
    def statement(self, date_from: dt.date | None = None, date_to: dt.date | None = None, *,
                  cost_center_id: int | None = None, project_id: int | None = None) -> dict[str, Any]:
        """القايمة كلها في لقطة واحدة من القاعدة.

        بيرجّع: ``totals`` (sales · returns · ns · cogs · gp · opex · op · other · np · tax · npat) · ``margins`` ·
        ``has_tax`` · ``fx`` (real / unreal: gain · loss · net + accounts) · ``rows`` = **كل** صفوف القايمة بالترتيب
        (``kind``: section · group · account · subtotal · net · section_total) — الشاشة بتختار منها حسب مستوى التفصيل
        بـ :func:`visible_rows`.
        """
        self._view()
        default_from, default_to = self.default_period()
        date_from, date_to = date_from or default_from, date_to or default_to
        if date_from > date_to:
            date_from, date_to = date_to, date_from
        with self.db.atomic() as tx:
            # لقطة واحدة: كل الحسابات من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            accounts = self.repository.accounts(tx)
            cc = None
            if cost_center_id:
                centers = self.repository.cost_centers(tx)
                if not any(int(c["id"]) == int(cost_center_id) for c in centers):
                    raise BusinessError("مركز التكلفة ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
                cc = _subtree(centers, int(cost_center_id))
            if project_id and not any(int(p["id"]) == int(project_id) for p in self.repository.projects(tx)):
                raise BusinessError("أمر التوريد ده مش موجود (ممكن يكون اتمسح) — دوس «تحديث».")
            sums = {int(r["account_id"]): r for r in self.repository.amounts(
                date_from, date_to, cc, int(project_id) if project_id else None, tx)}
        result = build(accounts, sums)
        result.update({"date_from": date_from, "date_to": date_to, "cost_center_id": cost_center_id or None,
                       "project_id": project_id or None})
        return result


# ---- الحساب (من غير قاعدة — بيتختبر لوحده) ---------------------------------------------
def _subtree(rows: list[dict], root: int) -> list[int]:
    kids: dict[int, list[int]] = {}
    for r in rows:
        if r["parent_id"] is not None:
            kids.setdefault(int(r["parent_id"]), []).append(int(r["id"]))
    out, stack = [], [int(root)]
    while stack:
        cur = stack.pop()
        out.append(cur)
        stack.extend(kids.get(cur, []))
    return out


def _fx_kind(a: dict) -> str | None:
    keys = set(filter(None, (a.get("default_keys") or "").split(","))) | {a.get("role_code") or ""}
    if keys & FX_UNREAL:
        return "unreal"
    if keys & FX_REAL:
        return "real"
    return None


def build(accounts: list[dict], sums: dict[int, dict]) -> dict[str, Any]:
    """صفوف القايمة والإجماليات من الدليل (``accounts`` بالترتيب بالكود) والمبالغ (``sums`` لكل حساب فرعي)."""
    by_id = {int(a["id"]): a for a in accounts}

    def group_of(a: dict) -> dict:
        """الحساب الرئيسي في المستوى التاني (أو الحساب نفسه لو هو في المستوى التاني أو الأول)."""
        cur = a
        while int(cur["level"]) > 2 and cur["parent_id"] is not None and int(cur["parent_id"]) in by_id:
            cur = by_id[int(cur["parent_id"])]
        return cur

    # الحسابات الفرعية اللي اتحرّكت ← (القسم، المجموعة)
    leaves: list[dict] = []
    for a in accounts:
        aid = int(a["id"])
        if not a["is_leaf"] or aid not in sums:
            continue
        section = "tax" if a.get("role_code") == TAX_ROLE else CLASS_SECTION.get(a["classification"])
        if section is None:
            continue
        group = a if section == "tax" else group_of(a)
        leaves.append({"a": a, "id": aid, "section": section, "group": int(group["id"]),
                       "amount": Decimal(sums[aid]["amount"]), "lines": int(sums[aid]["lines"]),
                       "fx": _fx_kind(a)})

    section_sum = {s: sum((x["amount"] for x in leaves if x["section"] == s), ZERO)
                   for s in ("rev", "cogs", "opex", "other", "tax")}
    sales = sum((x["amount"] for x in leaves if x["a"]["classification"] == "operating_rev"
                 and x["section"] == "rev"), ZERO)
    t: dict[str, Decimal] = {"sales": sales, "returns": section_sum["rev"] - sales, "ns": section_sum["rev"],
                             "cogs": section_sum["cogs"], "opex": section_sum["opex"], "other": section_sum["other"],
                             "tax": section_sum["tax"]}
    t["gp"] = t["ns"] + t["cogs"]
    t["op"] = t["gp"] + t["opex"]
    t["np"] = t["op"] + t["other"]
    t["npat"] = t["np"] + t["tax"]
    has_tax = any(x["section"] == "tax" for x in leaves)
    ns = t["ns"]

    # ---- الصفوف ----
    rows: list[dict[str, Any]] = []

    def add(kind: str, name: str, amount: Decimal | None = None, **data: Any) -> None:
        rows.append({"id": f"{kind}:{len(rows) + 1}", "kind": kind, "code": data.pop("code", ""), "name": name,
                     "amount": amount, "pct": pct(amount, ns), "depth": data.pop("depth", 0), **data})

    def sort_key(aid: int) -> tuple:
        a = by_id[aid]
        rank = {"real": 0, "unreal": 1}.get(_fx_kind(a) or "", 2) if a["is_leaf"] else 2
        return (rank, a["code"])

    def add_groups(section: str) -> None:
        mine = [x for x in leaves if x["section"] == section]
        for gid in sorted({x["group"] for x in mine}, key=lambda g: by_id[g]["code"]):
            g_leaves = [x for x in mine if x["group"] == gid]
            g = by_id[gid]
            amount = sum((x["amount"] for x in g_leaves), ZERO)
            # الشجرة تحت المجموعة: الحسابات الفرعية واللي فوقها لحد المجموعة (بمجموع اللي تحتها)
            node_sum: dict[int, Decimal] = {}
            children: dict[int, set[int]] = {}
            for x in g_leaves:
                cur = x["a"]
                node_sum[int(cur["id"])] = node_sum.get(int(cur["id"]), ZERO) + x["amount"]
                while int(cur["id"]) != gid and cur["parent_id"] is not None:
                    parent = int(cur["parent_id"])
                    children.setdefault(parent, set()).add(int(cur["id"]))
                    if parent != gid:
                        node_sum[parent] = node_sum.get(parent, ZERO) + x["amount"]
                    cur = by_id[parent]
            key = f"{section}:{gid}"
            add("group", g["name"], amount, code=g["code"], account_id=gid, group=key, section=section,
                is_leaf=bool(g["is_leaf"]), has_children=bool(children.get(gid)),
                fx=_fx_kind(g) if g["is_leaf"] else None)

            def walk(parent: int, depth: int) -> None:
                for cid in sorted(children.get(parent, ()), key=sort_key):
                    c = by_id[cid]
                    add("account", c["name"], node_sum[cid], code=c["code"], account_id=cid, group=key,
                        section=section, depth=depth, is_leaf=bool(c["is_leaf"]),
                        has_children=bool(children.get(cid)), fx=_fx_kind(c) if c["is_leaf"] else None)
                    walk(cid, depth + 1)

            walk(gid, 1)

    for section, title, total_key, total_text in SECTIONS:
        add("section", title, section=section)
        add_groups(section)
        if section != "rev":
            add("section_total", SECTION_TOTALS[section], t[section], section=section)
        if total_key == "np":
            loss = t["np"] < -CENT
            name = ("صافي الخسارة" if loss else "صافي الربح") + (" قبل الضرايب" if has_tax else " (قبل الضرايب)")
            add("net" if not has_tax else "subtotal", name, t["np"], key="np", loss=loss)
        else:
            add("subtotal", total_text, t[total_key], key=total_key)
    if has_tax:
        add("section", "ضريبة الدخل", section="tax")
        add_groups("tax")
        add("section_total", SECTION_TOTALS["tax"], t["tax"], section="tax")
        loss = t["npat"] < -CENT
        add("net", ("صافي الخسارة" if loss else "صافي الربح") + " بعد الضرايب", t["npat"], key="npat", loss=loss)

    # ---- فروق العملة ----
    fx: dict[str, Any] = {}
    for kind in ("real", "unreal"):
        mine = [x for x in leaves if x["fx"] == kind]
        gain = sum((x["amount"] for x in mine if x["a"]["account_type"] == "revenue"), ZERO)
        loss = sum((x["amount"] for x in mine if x["a"]["account_type"] == "expense"), ZERO)
        fx[kind] = {"name": FX_NAMES[kind], "gain": gain, "loss": loss, "net": gain + loss,
                    "accounts": [{"code": x["a"]["code"], "name": x["a"]["name"], "amount": x["amount"],
                                  "type": x["a"]["account_type"]} for x in mine]}
    fx["net"] = fx["real"]["net"] + fx["unreal"]["net"]
    fx["any"] = any(fx[k]["accounts"] for k in ("real", "unreal"))
    final = t["npat"] if has_tax else t["np"]
    return {
        "totals": t, "has_tax": has_tax, "final": final, "loss": final < -CENT, "fx": fx, "rows": rows,
        "margins": {"gp": pct(t["gp"], ns), "np": pct(final, ns), "opex": pct(-t["opex"], ns)},
        "accounts": len(leaves),
    }


def visible_rows(result: dict[str, Any], level: int = DEFAULT_LEVEL, open_groups: set[str] | None = None,
                 ) -> list[dict[str, Any]]:
    """صفوف العرض حسب مستوى التفصيل: 1 الأقسام (مجموع كل قسم + المجاميع) · 2 الحسابات الرئيسية (والمجموعة المفتوحة
    ▾ بتطلع حساباتها) · 3 كل الحسابات."""
    level = int(level) if int(level or 0) in LEVELS else DEFAULT_LEVEL
    open_groups = open_groups or set()
    out = []
    for r in result["rows"]:
        kind = r["kind"]
        if level == 1:
            keep = kind in ("subtotal", "net", "section_total")
        elif kind == "section_total":
            keep = False
        elif kind == "account":
            keep = level == 3 or r["group"] in open_groups
        elif kind == "section":
            keep = any(x["kind"] == "group" and x["section"] == r["section"] for x in result["rows"])
        else:
            keep = True
        if keep:
            out.append({**r, "open": level == 3 or r.get("group") in open_groups})
    return out
