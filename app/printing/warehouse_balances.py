"""طباعة أرصدة مخزن بنفس تصميم «جدول المخازن»: مجموعة «فاتورة» ومجموعة «بيان» (الكمية · سعر التكلفة · القيمة) ثم الرصيد.

الشاشة بتكتب «3 أسعار»، والورقة بتفصّلهم: صف ملوّن لكل صنف بإجمالياته، وتحته سطر لكل سعر بكميته وقيمته واسم الصنف قدامه.

الصفوف والإجماليات والتكلفة من خدمة التقرير نفسها؛ هنا التنسيق بس. أعمدة التكلفة والقيمة بتتطبع بس لو الخدمة
رجّعتها (صلاحية إظهار التكلفة ومخزن حقيقي) حتى لو كانت ظاهرة في ⚙ الأعمدة.
"""
from itertools import zip_longest

from reportlab.lib.colors import toColor

from app.printing.arial import WIDTH
from app.printing.landscape import (
    DIM, END_BG, GREEN, GROUP_BG, GROUP_END, GROUP_INK, INK, OUT, RED, STOCK, TABLE_TOP, WHITE, Column, ItemTable, cards, closing, frame, render,
    table_head,
)
from app.printing.reports import box
from app.services.stock_ledger_service import fmt_qty
from app.services.warehouse_report_service import KINDS

BAND = 15
# لون كل نوع وخلفية عناوينه الفاتحة زي رأس الشاشة.
GROUPS = {kind: tuple(map(toColor, pair)) for kind, pair in
          dict(invoice=("#2C527C", "#E7EFF8"), statement=("#916222", "#FFF2DB")).items()}
SUBS = {"": "الكمية", "_cost": "سعر\nالتكلفة", "_value": "القيمة"}
COST_KEYS = {"invoice_cost", "invoice_value", "statement_cost", "statement_value", "value"}
# العرض بالنقطة قبل ما يصغر لو الأعمدة كتير · الصنف بياخد الباقي ومايقلش عن NAME.
FIXED = {"unit": 44, "": 62, "_cost": 62, "_value": 74, "ending": 70, "value": 84}
NAME = 200


def split(key):
    """(النوع، اللاحقة) لأعمدة فاتورة وبيان، و(None، المفتاح) لغيرها."""
    kind = key.split("_")[0]
    return (kind, key[len(kind):]) if kind in KINDS else (None, key)


def price_lines(rows, keys):
    """صف لكل صنف (``group``) وتحته سطر لكل سعر: الفاتورة والبيان جنب بعض، والنوع اللي سعره مش معروض مابيتفصّلش."""
    kinds = [kind for kind in KINDS if f"{kind}_cost" in keys]
    lines = []
    for row in rows:
        lines.append(dict(row, group=True))
        for layers in zip_longest(*(row[f"{kind}_costs"] for kind in kinds)):
            line = {key: row[key] for key in ("code", "name", "unit")}
            for kind, layer in zip(kinds, layers):
                if layer:
                    line.update({kind: layer["qty"], f"{kind}_cost": layer["cost"], f"{kind}_value": layer["value"]})
            lines.append(line)
    return lines


class _WarehouseBalances(ItemTable):
    TITLE = "أرصدة مخزن"

    def layout(self, columns):
        res = self.r
        self.keys = [key for key, _ in columns
                     if (res["show_cost"] or key not in COST_KEYS) and split(key)[0] in (None, *res["kinds"])]
        widths = [FIXED[split(k)[1]] for k in self.keys[1:]]
        scale = min(1, (WIDTH - NAME) / sum(widths)) if widths else 1
        self.widths = [WIDTH - sum(widths) * scale, *(w * scale for w in widths)]
        if any(key.endswith("_cost") for key in self.keys):
            self.rows = price_lines(self.rows, self.keys)
            self.LINES = len(self.rows)

    def _shade(self, index):
        if "group" in self.rows[index]:
            return GROUP_BG
        return super()._shade(index) if self.rows is self.r["rows"] else WHITE

    def _keep(self, index):
        """صف الصنف مع أول سعر تحته."""
        return "group" in self.rows[index] and "group" not in self.rows[min(index + 1, len(self.rows) - 1)]

    @property
    def EMPTY_TEXT(self):
        scope = self.r["scope"]
        return ("وحدة الصنف مختلفة عن الوحدة المختارة" if scope["item"] and scope["unit"]
                else "مفيش أصناف مطابقة للاختيارات")

    def _head(self, y):
        heads = []
        for key, width in zip(self.keys, self.widths):
            kind, suffix = split(key)
            if kind:
                dark, pale = GROUPS[kind]
                heads.append(Column(width, SUBS[suffix], KINDS[kind], pale, dark, dark))
                continue
            title = dict(name="الصنف", unit="الوحدة", ending="الرصيد", value="إجمالي\nالقيمة")[key]
            heads.append(Column(width, title, bg=GREEN if key in ("ending", "value") else STOCK))
        return table_head(self.pdf, y, heads, self.HEAD, BAND, "#B8C4CF")

    def _cells(self, y, height, row, ink=None):
        total, group = ink is not None, "group" in row
        ink = GROUP_INK if group else ink
        for key, x, width in self._each():
            if key == "unit":
                self._put(x, y, height, width, row["unit"], ink or INK, total or group, 9.4)
                continue
            value = row.get(key)
            if group and key.endswith("_cost"):   # الأسعار في السطور اللي تحت
                if not row[key + "s"]:
                    self._put(x, y, height, width, "—", DIM)
                continue
            if value is None:   # نوع أسعاره خلصت قبل التاني · والإجمالي مالوش سعر
                continue
            strong = key in ("ending", "value")
            if strong and not total:
                box(self.pdf, x - width, y, width, height, GROUP_END if group else END_BG)
            if key.endswith("_cost"):
                shown = f"{value:,.2f}" if value == round(value, 2) else fmt_qty(value)
            elif key.endswith("value"):
                shown = f"{value:,.2f}"
            else:
                shown = fmt_qty(value) if value or strong or row.get(key + "_costs") else "—"
            color = (ink if total else RED if value < 0 else GREEN if strong else DIM if shown == "—" else ink or INK)
            self._put(x, y, height, width, shown, color, total or strong or group)

    def _cards(self):
        res = self.r

        def values(key):
            return [f"{fmt_qty(t[key])}  {t['unit']}" for t in self.totals] or ["—"]
        count = [f"{len(res['rows']):,}  صنف"]
        zero = sum(1 for r in res["rows"] if not r["ending"])
        if zero:
            count.append(f"{zero:,}  رصيده صفر")
        items = [("عدد الأصناف", count, STOCK, WHITE)]
        if len(res["kinds"]) == 1:   # نوع واحد: حركته من أول السنة بدل الفاتورة والبيان
            items += [("الوارد من أول السنة", values("received"), GREEN, WHITE),
                      ("المنصرف من أول السنة", values("issued"), OUT, WHITE)]
        else:
            items += [(f"رصيد {KINDS[k]}", values(k), GROUPS[k][0], WHITE) for k in KINDS]
        items.append(("إجمالي الكمية", values("ending"), GREEN, END_BG))
        if res["show_cost"]:
            items.append(("إجمالي القيمة بالجنيه", [f"{sum(t['value'] for t in self.totals):,.2f}"], GREEN, END_BG))
        return cards(self.pdf, TABLE_TOP, items)

    def _header(self, page):
        res, units = self.r, len(self.totals)
        warehouse = res["warehouse"]
        note = ("القيمة = الكمية × سعر تكلفتها" if res["show_cost"]
                else "الرصيد = أول السنة + الوارد − المنصرف")
        frame(self.pdf, self.logo, page, title=self.TITLE, demo=self.demo,
              period=f"الرصيد في  {res['scope']['end']:%d/%m/%Y}",
              side=(warehouse["name_ar"], "مخزن وهمي  •  كميات بس" if warehouse["is_virtual"]
                    else "الكميات بالوحدة الأساسية"),
              scope=self.scope, note=note,
              status=f"{len(res['rows']):,} صنف  •  " + ("وحدة واحدة" if units < 2 else f"{units} وحدات"))

    def _closing(self, y):
        ok = self.r["balanced"]
        message = ("الأرصدة مطابقة لحركة المخزن: أول السنة + الوارد − المنصرف = الرصيد" if ok
                   else "فيه صنف رصيده مش مطابق لحركة المخزن — راجع حركاته")
        parts = [f"الرصيد  {fmt_qty(t['ending'])}  {t['unit']}" for t in self.totals[:4]]
        closing(self.pdf, y, ok, message, parts, ("أمين المخزن", "مراجعة", "اعتماد"))


def warehouse_balances_pdf(result, company, shown_columns, **options):
    return render(_WarehouseBalances, result, company, shown_columns, **options)
