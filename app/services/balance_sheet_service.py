"""«🏛 الميزانية العمومية» (قائمة المركز المالي) — المرحلة 12 «التقارير» (تاني القوائم المالية — النموذج 3 «جنب بعض»،
اختيار المستخدم وقراراته 2026-12-13 — mockups/phase12/07_balance_sheet.html).

```
🏦 الأصول (يمين)                         │ 📄 الخصوم وحقوق الملكية (شمال)
الأصول المتداولة   ← إجمالي              │ الخصوم المتداولة      ← إجمالي
الأصول غير المتداولة ← إجمالي            │ الخصوم طويلة الأجل    ← إجمالي ← إجمالي الخصوم
إجمالي الأصول                            │ حقوق الملكية (+ صافي ربح السنة) ← إجمالي
                                         │ إجمالي الخصوم وحقوق الملكية
⚖ الأصول = الخصوم + حقوق الملكية ✔ · النسب المالية (التداول · السريعة · النقدية · المديونية · الملكية)
```
* **الأقسام من الدليل مش من أكواد ثابتة**: النوع (``account_type``: أصول / خصوم / حقوق ملكية) + التصنيف
  (``classification``: ``current`` متداول / ``noncurrent`` غير متداول) لكل حساب فرعي — الحساب المتصنّف غلط بيتصلّح من
  «شجرة الحسابات».
* **«الحساب الرئيسي» (المجموعة)** = جد الحساب في المستوى 3 للأصول والخصوم (``11 المتداولة ← 1101 النقدية``) وفي
  المستوى 2 لحقوق الملكية (``3 ← 31 رأس المال``) — أو الحساب نفسه لو مستواه أقل (``GROUP_LEVEL``).
* **المبلغ بإشارة الجانب**: الأصول = مدين − دائن · الخصوم وحقوق الملكية = دائن − مدين — فمجمع الإهلاك تحت الأصول
  الثابتة وجاري الشركاء المدين (مسحوبات) تحت حقوق الملكية بيطلعوا بالسالب (بين قوسين) · الأرصدة العكسية بالصافي.
* **صافي ربح السنة** (من أول السنة المالية لحد التاريخ) **سطر لوحده في حقوق الملكية = نفس رقم «📊 قائمة الدخل»** ·
  وأرباح السنين اللي قبلها لسه ماتقفلتش بتتحط على «الأرباح المحتجزة» (زي ميزان المراجعة).
* **من غير قيد الإقفال افتراضياً** + ☑ «بعد الإقفال» (الربح بيبان جوه المحتجزة) — الإجمالي واحد في الحالتين.
* **كله من دفتر اليومية** (المرحّل بس) ← **رصيد كل حساب = رصيده في ميزان المراجعة لنفس التاريخ** والجانبين متساويين.
* «في تاريخ» = **آخر الشهر ده** افتراضياً · مستوى التفصيل: 1 الأقسام · 2 الحسابات الرئيسية (الافتراضي — ▸ بيفتح
  الفرعي) · 3 كل الحسابات · الحسابات اللي رصيدها صفر مابتظهرش · مفيش فلتر مركز تكلفة ولا أمر توريد (الشركة كلها).
* **الشبكة:** قراية بس من غير قفل · SUM واحد لكل حساب · كله في transaction قراية واحدة (REPEATABLE READ READ ONLY).
* صلاحيات لوحدها: ``rep.balance_sheet.view`` · ``.export`` — في «📈 التقارير ← 📑 القوائم المالية».
"""

from __future__ import annotations

import datetime as dt
from decimal import Decimal
from typing import Any

from app.database.db import Database, get_db
from app.repositories.balance_sheet_repository import BalanceSheetRepository
from app.services.income_statement_service import end_of_month
from app.services.permission_service import PermissionService

PERM = "rep.balance_sheet"
ZERO = Decimal("0")
CENT = Decimal("0.005")
LEVELS = {1: "الأقسام", 2: "الحسابات الرئيسية", 3: "كل الحسابات"}
DEFAULT_LEVEL = 2
GROUP_LEVEL = {"asset": 3, "liability": 3, "equity": 2}
SECTION_NAMES = {"ca": "الأصول المتداولة", "nca": "الأصول غير المتداولة", "cl": "الخصوم المتداولة",
                 "ncl": "الخصوم طويلة الأجل", "eq": "حقوق الملكية"}
SIDES = {"assets": ("ca", "nca"), "le": ("cl", "ncl", "eq")}
SIDE_NAMES = {"assets": "🏦 الأصول", "le": "📄 الخصوم وحقوق الملكية"}
CASH_ROLES = {"cash", "bank"}
INVENTORY_ROLES = {"inventory"}


def section_of(account: dict) -> str | None:
    kind, cls = account["account_type"], account["classification"]
    if kind == "asset":
        return "nca" if cls == "noncurrent" else "ca"
    if kind == "liability":
        return "ncl" if cls == "noncurrent" else "cl"
    if kind == "equity":
        return "eq"
    return None


def roles_up(account: dict, by_id: dict[int, dict]) -> set[str]:
    """أدوار الحساب وكل آبائه، بنفس تعريف النقدية في القائمتين."""
    roles = set()
    while account is not None:
        if account.get("role_code"):
            roles.add(account["role_code"])
        account = by_id.get(account["parent_id"])
    return roles


def is_cash_account(account: dict, by_id: dict[int, dict]) -> bool:
    return (account["is_leaf"] and section_of(account) == "ca"
            and bool(roles_up(account, by_id) & CASH_ROLES))


def pct(value: Decimal | None, base: Decimal) -> Decimal | None:
    """النسبة من إجمالي الأصول (``None`` لو الأصول صفر)."""
    if value is None or abs(base) < CENT:
        return None
    return (Decimal(value) / base * 100).quantize(Decimal("0.1"))


def ratio(num: Decimal, den: Decimal) -> Decimal | None:
    if abs(den) < CENT:
        return None
    return (num / den).quantize(Decimal("0.01"))


class BalanceSheetService:
    PERM = PERM

    def __init__(self, db: Database | None = None, repository: BalanceSheetRepository | None = None) -> None:
        self.db = db or get_db()
        self.repository = repository or BalanceSheetRepository(self.db)

    def _view(self) -> None:
        PermissionService.require(f"{PERM}.view")

    def year_of(self, d: dt.date) -> dict:
        year = self.repository.year_for(d)
        if year:
            return year
        return {"id": None, "year_code": str(d.year), "start_date": d.replace(month=1, day=1),
                "end_date": d.replace(month=12, day=31)}

    def year_start(self, d: dt.date) -> dt.date:
        return self.year_of(d)["start_date"]

    def default_date(self, today: dt.date | None = None) -> dt.date:
        """آخر الشهر ده (قرار المستخدم 2026-12-13)."""
        return end_of_month(today or dt.date.today())

    def quick_dates(self, today: dt.date | None = None) -> dict[str, dt.date]:
        """التواريخ السريعة: النهارده · آخر الشهر ده · آخر الشهر اللي فات · آخر السنة اللي فاتت."""
        today = today or dt.date.today()
        return {"today": today, "month_end": end_of_month(today),
                "last_month_end": today.replace(day=1) - dt.timedelta(days=1),
                "last_year_end": self.year_start(today) - dt.timedelta(days=1)}

    # ---- القايمة -----------------------------------------------------------------
    def statement(self, as_of: dt.date | None = None, *, include_closing: bool = False) -> dict[str, Any]:
        """الميزانية كلها في لقطة واحدة من القاعدة.

        بيرجّع: ``totals`` (ca · nca · assets · cl · ncl · liab · eq · le · profit · wc · inventory · cash · diff) ·
        ``balanced`` · ``ratios`` · ``rows`` = **كل** صفوف الجانبين بالترتيب (``side``: assets / le · ``kind``: section ·
        group · account · profit · section_total · subtotal · grand) — الشاشة بتختار منها بـ :func:`visible_rows`.
        """
        self._view()
        as_of = as_of or self.default_date()
        with self.db.atomic() as tx:
            # لقطة واحدة: كل الحسابات من نفس اللحظة حتى لو جهاز تاني بيرحّل — من غير قفل.
            tx.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
            year = self.repository.year_for(as_of, tx) or self.year_of(as_of)
            accounts = self.repository.accounts(tx)
            sums = self.repository.balances(as_of, year["start_date"], include_closing, tx)
            retained = self.repository.retained_account(tx)
        result = build(accounts, sums, retained)
        last_day = as_of == year["end_date"]
        loss = result["totals"]["profit"] < -CENT
        word = "صافي خسارة" if loss else "صافي ربح"
        profit_name = (f"{word} سنة {year['year_code']}" if last_day
                       else f"{word} السنة الحالية {year['year_code']} (من أول السنة)")
        for r in result["rows"]:
            if r["kind"] == "profit":
                r["name"] = profit_name
        result.update({"as_of": as_of, "year_start": year["start_date"], "year_code": year["year_code"],
                       "include_closing": bool(include_closing), "profit_name": profit_name, "profit_loss": loss})
        return result


# ---- الحساب (من غير قاعدة — بيتختبر لوحده) ---------------------------------------------
def build(accounts: list[dict], sums: list[dict], retained: dict | None = None) -> dict[str, Any]:
    """صفوف الجانبين والإجماليات والنسب من الدليل (``accounts`` بالترتيب بالكود) وأرصدة الحسابات الفرعية."""
    by_id = {int(a["id"]): a for a in accounts}
    balance: dict[int, Decimal] = {}
    profit = carried = ZERO
    for s in sums:
        if s["statement"] == "is":
            profit += Decimal(s["profit"])
            carried += Decimal(s["carried"])
        else:
            balance[int(s["account_id"])] = Decimal(s["balance"])
    retained_id = int(retained["id"]) if retained and int(retained["id"]) in by_id else None
    orphan_carried = ZERO
    if abs(carried) >= CENT:
        if retained_id is not None:
            balance[retained_id] = balance.get(retained_id, ZERO) - carried       # مدين − دائن
        else:
            orphan_carried = carried

    def group_of(a: dict) -> dict:
        depth = GROUP_LEVEL.get(a["account_type"], 2)
        cur = a
        while int(cur["level"]) > depth and cur["parent_id"] is not None and int(cur["parent_id"]) in by_id:
            cur = by_id[int(cur["parent_id"])]
        return cur

    leaves: list[dict] = []
    for a in accounts:
        aid = int(a["id"])
        section = section_of(a)
        if not a["is_leaf"] or section is None or aid not in balance:
            continue
        raw = balance[aid]
        amount = raw if a["account_type"] == "asset" else -raw
        if abs(amount) < CENT:
            continue
        roles = roles_up(a, by_id)
        leaves.append({"a": a, "id": aid, "section": section, "group": int(group_of(a)["id"]), "amount": amount,
                       "cash": is_cash_account(a, by_id), "inventory": bool(roles & INVENTORY_ROLES),
                       # أرباح سنين لسه ماتقفلتش جوه رصيد المحتجزة (للتلميح على السطر)
                       "carried": carried if aid == retained_id and abs(carried) >= CENT else ZERO})

    sec_sum = {s: sum((x["amount"] for x in leaves if x["section"] == s), ZERO) for s in SECTION_NAMES}
    t: dict[str, Decimal] = {**sec_sum, "profit": profit}
    t["eq"] = sec_sum["eq"] + profit + orphan_carried
    t["assets"] = t["ca"] + t["nca"]
    t["liab"] = t["cl"] + t["ncl"]
    t["le"] = t["liab"] + t["eq"]
    t["wc"] = t["ca"] - t["cl"]
    t["inventory"] = sum((x["amount"] for x in leaves if x["section"] == "ca" and x["inventory"]), ZERO)
    t["cash"] = sum((x["amount"] for x in leaves if x["section"] == "ca" and x["cash"]), ZERO)
    t["diff"] = t["assets"] - t["le"]
    assets = t["assets"]

    rows: list[dict[str, Any]] = []

    def add(side: str, kind: str, name: str, amount: Decimal | None = None, **data: Any) -> None:
        rows.append({"id": f"{side}:{kind}:{len(rows) + 1}", "side": side, "kind": kind,
                     "code": data.pop("code", ""), "name": name, "amount": amount, "pct": pct(amount, assets),
                     "depth": data.pop("depth", 0), **data})

    def add_groups(side: str, section: str) -> None:
        mine = [x for x in leaves if x["section"] == section]
        for gid in sorted({x["group"] for x in mine}, key=lambda g: by_id[g]["code"]):
            g_leaves = [x for x in mine if x["group"] == gid]
            g = by_id[gid]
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
            g_carried = sum((x["carried"] for x in g_leaves), ZERO)
            add(side, "group", g["name"], sum((x["amount"] for x in g_leaves), ZERO), code=g["code"],
                account_id=gid, group=key, section=section, is_leaf=bool(g["is_leaf"]),
                has_children=bool(children.get(gid)), carried=g_carried)

            def walk(parent: int, depth: int) -> None:
                for cid in sorted(children.get(parent, ()), key=lambda c: by_id[c]["code"]):
                    c = by_id[cid]
                    c_carried = sum((x["carried"] for x in g_leaves if x["id"] == cid), ZERO)
                    add(side, "account", c["name"], node_sum[cid], code=c["code"], account_id=cid, group=key,
                        section=section, depth=depth, is_leaf=bool(c["is_leaf"]),
                        has_children=bool(children.get(cid)), carried=c_carried)
                    walk(cid, depth + 1)

            walk(gid, 1)

    def has_rows(section: str) -> bool:
        if section == "eq" and (abs(profit) >= CENT or abs(orphan_carried) >= CENT):
            return True
        return any(x["section"] == section for x in leaves)

    for side, sections in SIDES.items():
        for section in sections:
            if has_rows(section):
                add(side, "section", SECTION_NAMES[section], section=section)
                add_groups(side, section)
                if section == "eq":
                    if abs(orphan_carried) >= CENT:
                        add(side, "group", "أرباح سنين لسه ماتقفلتش", orphan_carried, section=section,
                            group="eq:carried", is_leaf=True, has_children=False)
                    if abs(profit) >= CENT:
                        add(side, "profit", "صافي ربح السنة الحالية (من أول السنة)", profit, section=section,
                            group="eq:profit", loss=profit < -CENT)
                add(side, "section_total", f"إجمالي {SECTION_NAMES[section]}", t[section], section=section)
            if section == "ncl":
                add(side, "subtotal", "إجمالي الخصوم", t["liab"], key="liab")
        add(side, "grand", "إجمالي الأصول" if side == "assets" else "إجمالي الخصوم وحقوق الملكية",
            t["assets"] if side == "assets" else t["le"], key="assets" if side == "assets" else "le")

    cl = t["cl"]
    ratios = [
        {"key": "current", "name": "نسبة التداول", "value": ratio(t["ca"], cl), "unit": "x",
         "note": "الأصول المتداولة ÷ الخصوم المتداولة"},
        {"key": "quick", "name": "النسبة السريعة", "value": ratio(t["ca"] - t["inventory"], cl), "unit": "x",
         "note": "(المتداولة − المخزون) ÷ الخصوم المتداولة"},
        {"key": "cash", "name": "النسبة النقدية", "value": ratio(t["cash"], cl), "unit": "x",
         "note": "(الخزائن + البنوك) ÷ الخصوم المتداولة"},
        {"key": "debt", "name": "نسبة المديونية", "value": pct(t["liab"], assets), "unit": "%",
         "note": "الخصوم ÷ الأصول"},
        {"key": "equity", "name": "نسبة الملكية", "value": pct(t["eq"], assets), "unit": "%",
         "note": "حقوق الملكية ÷ الأصول"},
    ]
    return {"totals": t, "balanced": abs(t["diff"]) < CENT, "ratios": ratios, "rows": rows,
            "accounts": len(leaves), "carried": carried,
            "retained_id": retained_id}


def visible_rows(result: dict[str, Any], side: str, level: int = DEFAULT_LEVEL,
                 open_groups: set[str] | None = None) -> list[dict[str, Any]]:
    """صفوف جانب واحد (``assets`` / ``le``) حسب مستوى التفصيل: 1 الأقسام (إجمالي كل قسم + المجاميع) · 2 الحسابات
    الرئيسية (والمفتوح ▾ بيطلع حساباته) · 3 كل الحسابات."""
    level = int(level) if int(level or 0) in LEVELS else DEFAULT_LEVEL
    open_groups = open_groups or set()
    out = []
    for r in result["rows"]:
        if r["side"] != side:
            continue
        kind = r["kind"]
        if level == 1:
            keep = kind in ("section_total", "subtotal", "grand")
        elif kind == "account":
            keep = level == 3 or r["group"] in open_groups
        else:
            keep = True
        if keep:
            out.append({**r, "open": level == 3 or r.get("group") in open_groups})
    return out
