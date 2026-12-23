"""الأساس المشترك لطباعة تقريري المهندسين (صرف النسب · كشف الحساب): الفلاتر والكروت في أول صفحة بس، ونص الخانة من الخدمة زي الشاشة."""
from app.printing.arial import INK
from app.printing.trade_report import DetailReport


def ltr(value):
    return f"\u200e{value}\u200e"


def line(value):
    plain = value.replace("\u200e", "")
    return plain if plain.isascii() else "\u200f" + value     # السطر اللي بيبدأ بكود لاتيني يفضل من اليمين


class EngineerReport(DetailReport):
    compact = True
    bold = ()                    # الأعمدة التقيلة
    flowing = ("engineer",)      # كلام بيتلف حتى لو كله لاتيني

    def _text(self, key, row):
        raise NotImplementedError

    def _color(self, key, row):
        return INK

    def _cells(self, row, first):
        cells = []
        for key, width in self.widths.items():
            bold = key in self.bold

            def fit(value, size):
                value = line(value)
                # الأرقام والتواريخ سطر واحد (بتصغر لو أعرض من العمود)، والأسماء بتتلف.
                return [value] if value.isascii() and key not in self.flowing else self.wrap(value, width - 2 * self.pad, size, bold)

            main, *under = self._text(key, row).split("\n")
            cells.append((fit(main, self.size), self.size, self._color(key, row), bold,
                          [part for text in under for part in fit(text, self.size - .85)]))
        return cells
