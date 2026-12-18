"""طباعة أرصدة الأصناف في كل المخازن بالنموذج ٢ «جدول المخازن»: عمود لكل مخزن تحت «الحقيقية» و«الوهمية».

الصفوف والإجماليات والأجزاء من خدمة التقرير نفسها؛ هنا التنسيق بس. «توزيع الكمية» في ⚙ الأعمدة بيبقى أعمدة المخازن.
"""
from reportlab.lib.colors import toColor
from reportlab.pdfbase.pdfmetrics import stringWidth

from app.printing.arial import FONTS, WIDTH
from app.printing.landscape import (
    DIM, END_BG, GREEN, INK, RED, STOCK, TABLE_TOP, WHITE, Column, ItemTable, cards, closing, frame, render, table_head,
)
from app.printing.reports import box
from app.services.stock_ledger_service import fmt_qty

VIRTUAL, REAL_PALE, VIRTUAL_PALE = map(toColor, ("#996018", "#E3F4EA", "#F6ECDD"))
BAND = 15
# عرض الأعمدة الثابتة بالنقطة · عمود المخزن بيصغر لو المخازن كتير · الصنف بياخد الباقي.
FIXED = dict(unit=44, largest=100, percent=48, ending=72)
STORE, NAME = 76, 200


def two_lines(name, width, size=9.6):
    """اسم المخزن في رأس عموده: سطر واحد لو داخل، وإلا سطرين مقسومين عند أقرب مسافة للنص."""
    words = name.split()
    if len(words) < 2 or stringWidth(name, FONTS[1], size) <= width:
        return name
    cut = min(range(1, len(words)), key=lambda n: max(stringWidth(" ".join(words[:n]), FONTS[1], size),
                                                       stringWidth(" ".join(words[n:]), FONTS[1], size)))
    return " ".join(words[:cut]) + "\n" + " ".join(words[cut:])


class _Balances(ItemTable):
    TITLE = "أرصدة الأصناف في كل المخازن"

    def layout(self, columns):
        self.warehouses = {w["id"]: w for w in self.r["warehouses"]}
        keys = [key for key, _ in columns]
        stores = list(self.warehouses) if "distribution" in keys else []
        fixed = sum(FIXED[k] for k in keys if k in FIXED)
        store = min(STORE, (WIDTH - NAME - fixed) / len(stores)) if stores else 0
        # المخزن مفتاحه الـ id بتاعه، بترتيب الخدمة (الحقيقي الأول).
        self.keys = [k for key in keys for k in (stores if key == "distribution" else [key])]
        self.widths = [store if isinstance(k, int) else FIXED.get(k, 0) for k in self.keys]
        self.widths[0] = WIDTH - fixed - store * len(stores)

    @property
    def EMPTY_TEXT(self):
        scope = self.r["scope"]
        return ("وحدة الصنف مختلفة عن الوحدة المختارة" if scope["item"] and scope["unit"]
                else "مفيش أصناف مطابقة للاختيارات")

    def _head(self, y):
        heads = []
        for key, width in zip(self.keys, self.widths):
            if isinstance(key, int):
                w = self.warehouses[key]
                virtual = w["is_virtual"]
                group = "المخازن الوهمية" if virtual else "المخازن الحقيقية"
                heads.append(Column(width, two_lines(w["name"], width - 6), group,
                                    VIRTUAL_PALE if virtual else REAL_PALE, VIRTUAL if virtual else GREEN,
                                    VIRTUAL if virtual else GREEN))
                continue
            title = dict(name="الصنف", unit="الوحدة", largest="أكبر رصيد في", percent="نسبته", ending="الإجمالي")[key]
            heads.append(Column(width, title, bg=GREEN if key == "ending" else STOCK))
        return table_head(self.pdf, y, heads, self.HEAD, BAND, "#B8C4CF")

    def _cells(self, y, height, row, ink=None):
        total = ink is not None
        for key, x, width in self._each():
            if key == "unit":
                self._put(x, y, height, width, row["unit"], ink or INK, total, 9.4)
            elif key == "largest" and not total:
                self._put(x, y, height, width, row["largest"] or "—", INK if row["largest"] else DIM, size=9.4)
            elif key == "percent" and not total:
                value = row["percent"]
                self._put(x, y, height, width, f"{value:.1f}%" if value is not None else "—",
                          INK if value is not None else DIM)
            elif key == "ending" or isinstance(key, int):
                value = row["ending"] if key == "ending" else row["parts"].get(key, {}).get("ending", 0)
                if key == "ending" and not total:
                    box(self.pdf, x - width, y, width, height, END_BG)
                color = ink or (RED if value < 0 else GREEN if key == "ending" else INK if value else DIM)
                shown = fmt_qty(value) if value or key == "ending" else "—"
                self._put(x, y, height, width, shown, color, total or key == "ending")

    def _cards(self):
        def values(key):
            return [f"{fmt_qty(t[key])}  {t['unit']}" for t in self.totals] or ["—"]
        count = [f"{len(self.rows):,}  صنف"]
        zero = sum(1 for r in self.rows if not r["ending"])
        if zero:
            count.append(f"{zero:,}  رصيده صفر")
        return cards(self.pdf, TABLE_TOP, (
            ("عدد الأصناف", count, STOCK, WHITE),
            ("المخازن الحقيقية", values("real"), GREEN, WHITE),
            ("المخازن الوهمية", values("virtual"), VIRTUAL, WHITE),
            ("إجمالي الأرصدة", values("ending"), GREEN, END_BG)))

    def _header(self, page):
        units = len(self.totals)
        frame(self.pdf, self.logo, page, title=self.TITLE, demo=self.demo,
              period=f"الرصيد في  {self.r['scope']['end']:%d/%m/%Y}",
              side=("رصيد كل مخزن", "الكميات بالوحدة الأساسية"), scope=self.scope,
              status=f"{len(self.rows):,} صنف  •  " + ("وحدة واحدة" if units < 2 else f"{units} وحدات"),
              note="الإجمالي = المخازن الحقيقية + المخازن الوهمية")

    def _closing(self, y):
        ok = self.r["balanced"]
        message = ("الأرصدة مطابقة لحركة الأصناف: الحقيقي + الوهمي = الإجمالي" if ok
                   else "فيه فرق في الأرصدة — راجع حركات الأصناف")
        parts = [f"الإجمالي  {fmt_qty(t['ending'])}  {t['unit']}" for t in self.totals[:4]]
        closing(self.pdf, y, ok, message, parts, ("أمين المخزن", "مراجعة", "اعتماد"))


def item_warehouse_balances_pdf(result, company, shown_columns, **options):
    return render(_Balances, result, company, shown_columns, **options)
