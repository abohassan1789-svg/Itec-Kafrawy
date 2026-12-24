"""ملخص أمر التوريد. كل سطر مؤثر في الربح يدخل بند واحد فقط."""
from decimal import Decimal

from app.database.db import get_db
from app.repositories.project_profitability_repository import NO_ENGINEER, ProjectProfitabilityRepository
from app.services.errors import BusinessError
from app.services.permission_service import PermissionService
from app.services.project_service import STATUS_NAMES

ZERO = Decimal("0.00")
BUCKETS = {"revenue": "صافي الإيراد", "cogs": "تكلفة المبيعات", "buy": "مشتريات مباشرة",
           "direct": "مصروف مباشر", "shared": "مصروف موزّع", "commission": "نسبة مهندس المبيعات"}
COSTS = ("cogs", "buy", "direct", "shared", "commission")
SORTS = {"profit": "الأعلى ربحًا", "margin": "الأعلى هامشًا", "cost": "الأعلى تكلفة", "code": "رقم الأمر"}
OUTCOMES = {1: "رابح", -1: "خاسر", 0: "تعادل"}


def bucket(line):
    # الأول: السطور دي بالظبط هي اللي بتتشال من أساس حساب النسبة، أيًا كان حسابها أو مستندها.
    if line["is_commission"]:
        return "commission"
    # خصم البيع من الإيراد حتى لو حسابه في مصاريف البيع. خصم الشراء داخل صافي تكلفة السطر.
    if line["role_code"] == "disc_allowed" or line["account_type"] == "revenue" or line["classification"] == "returns":
        return "revenue"
    if line["source_type"] == "expense":
        return "shared" if line["alloc_mode"] == "multi" else "direct"
    if line["source_type"] in ("purchase_invoice", "purchase_return") and line["role_code"] != "cost_var":
        return "buy"
    if line["classification"] == "cogs":
        return "cogs"
    return "direct"


def profit_margin(profit, revenue):
    return profit / revenue if revenue > 0 else None


def summarize(lines):
    sums = dict.fromkeys(BUCKETS, ZERO)
    for line in lines:
        key = line["bucket"]
        sums[key] += line["effect"] if key == "revenue" else -line["effect"]
    sums["cost"] = sum((sums[k] for k in COSTS), ZERO)
    sums["profit"] = sums["revenue"] - sums["cost"]
    sums["margin"] = profit_margin(sums["profit"], sums["revenue"])
    return sums


def details(row, key):
    if key in BUCKETS:
        return [l for l in row["lines"] if l["bucket"] == key]
    if key == "cost":
        return [l for l in row["lines"] if l["bucket"] in COSTS]
    return row["lines"]


def _search(text):
    return text.casefold().translate(str.maketrans("أإآ", "ااا"))


def _matches_project(project, query):
    fields = ("code", "name", "customer", "customer_code")
    return query in _search(" ".join(project[key] or "" for key in fields))


class ProjectProfitabilityService:
    PERM = "rep.project_profitability"

    def __init__(self, db=None):
        self.db = db or get_db()
        self.repository = ProjectProfitabilityRepository(self.db)

    @classmethod
    def require_access(cls, *, export=False):
        codes = (cls.PERM + ".view", cls.PERM + ".export") if export else (cls.PERM + ".view",)
        PermissionService.require(*codes)

    def customers(self, customer_id=None):
        """عملاء أوامر التوريد: كلهم (وقت البحث بس) أو واحد."""
        self.require_access()
        return self.repository.customers(customer_id)

    def engineers(self, engineer_id=None):
        """مهندسين المبيعات اللي عليهم أوامر (وقت البحث بس) أو واحد."""
        self.require_access()
        return self.repository.engineers(engineer_id)

    def _engineer_name(self, engineer):
        """اسم المهندس المختار وقت التقرير نفسه (``None`` = الكل أو بدون مهندس)."""
        if engineer in (None, NO_ENGINEER):
            return None
        rows = self.repository.engineers(engineer)
        if not rows:
            raise BusinessError("مهندس المبيعات المختار مش موجود (ممكن يكون اتمسح).")
        return rows[0]["name"]

    def report(self, date_from, date_to, *, status=None, customer_id=None, engineer=None, keyword="", outcome=None,
               sort="profit"):
        self.require_access()
        if not date_from or not date_to or date_from > date_to:
            raise BusinessError("تاريخ البداية لازم يكون قبل النهاية أو نفس اليوم.")
        if ((status is not None and status not in STATUS_NAMES) or sort not in SORTS
                or (outcome is not None and outcome not in OUTCOMES)):
            raise BusinessError("راجع اختيارات الحالة والنتيجة والترتيب.")
        engineer_name = self._engineer_name(engineer)
        query = _search(keyword.strip())
        args = (date_from, date_to, status, customer_id, engineer)
        journal = (self.repository.searched_lines(*args, lambda project: _matches_project(project, query))
                   if query else self.repository.lines(*args))
        groups = {}
        for line in journal:
            key = bucket(line)
            line.update(bucket=key, category=BUCKETS[key])
            groups.setdefault(line["project_id"], []).append(line)
        rows = []
        counts = dict.fromkeys(OUTCOMES, 0)
        for pid, lines in groups.items():
            totals = summarize(lines)
            profit = totals["profit"]
            sign = (profit > 0) - (profit < 0)
            if outcome is not None and outcome != sign:
                continue
            counts[sign] += 1
            p = lines[0]
            rows.append(dict(id=pid, code=p["code"], item=f"{p['code']} — {p['name']}", customer=p["customer"],
                             state=STATUS_NAMES[p["status"]], lines=lines, **totals))
        rows.sort(key=lambda r: r["code"])
        if sort != "code":
            rows.sort(key=lambda r: (r[sort] is not None, r[sort] or ZERO), reverse=True)
        lines = [line for row in rows for line in row["lines"]]
        return dict(rows=rows, counts=counts, lines=lines, date_from=date_from, date_to=date_to,
                    keyword=keyword, outcome=outcome, status=status, customer_id=customer_id, engineer=engineer,
                    engineer_name=engineer_name,
                    **summarize(lines))
