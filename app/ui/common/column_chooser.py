"""«⚙ الأعمدة» — ميزة مشتركة لكل التقارير (المرحلة 12 — قرار المستخدم 2026-12-10: «ننفذها في دفتر الأستاذ الأول
وبعدين على باقي التقارير اللي اتعملت، وكل التقارير الجاية»).

المستخدم بيختار الأعمدة اللي تظهر من زرار «⚙ الأعمدة» (قايمة بعلامات ✓ + «↺ الأعمدة الافتراضية») · اختياره
بيتحفظ له في القاعدة (``sec.user_prefs`` — مفتاح لكل تقرير ``<TARGET>.columns``) فبيظهر معاه على أي جهاز ·
«البيان» ثابت · الإكسل بيطلّع الأعمدة اللي ظاهرة بس.

الاستخدام في أي تقرير (الشاشة فوق :class:`~app.ui.common.base_screen.BaseScreen`)::

    class XScreen(ColumnChooserMixin, BaseScreen):
        MONEY_START = 6                     # أول عمود فلوس — كلام صفوف الرصيد ممدود من «العمود المرساة» لحد قبله

        def __init__(self, ..., prefs=None):
            ...
            self._init_columns(prefs, self.service.db)      # قبل BaseScreen.__init__
            super().__init__(parent)

        def add_toolbar_buttons(self, layout):
            layout.addWidget(self.make_columns_button())

        def refresh_list(self):
            self.table.clearSpans()
            self._apply_columns()                           # قبل ملي الجدول (format_cell بيستخدم self._anchor)
            super().refresh_list()
            ...                                              # span صفوف الرصيد = self.label_span()

        def export_excel(self):
            ... export_rows_to_excel(path, title, self.shown_columns(), rows, self.format_cell)

* «العمود المرساة» ``_anchor`` = أول عمود ظاهر قبل أعمدة الفلوس — عليه كلام صفوف الرصيد والإجمالي.
* ``auto_hidden_columns()`` = أعمدة الشاشة نفسها بتخبيها (مثلاً عمود الخزنة لما تكون خزنة واحدة) — بتتخبى حتى
  لو المستخدم مختارها، ولما ترجع تظهر بترجع على اختياره.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QPushButton

from app.services.user_prefs_service import UserPrefsService

Column = tuple[str, str]


class ColumnChooserMixin:
    """بيتحط قبل ``BaseScreen``: ``class X(ColumnChooserMixin, BaseScreen)``."""

    COLUMNS: list[Column]
    TARGET: str
    DEFAULT_COLUMNS: tuple[str, ...] | None = None   # None = كل الأعمدة (اللي كانت ظاهرة قبل الميزة)
    LOCKED_COLUMNS: tuple[str, ...] = ("description",)   # «البيان» ثابت (عليه كلام صفوف الرصيد والإجمالي)
    NEW_COLUMNS: tuple[str, ...] = ()                # أعمدة اتضافت بعد ما الناس حفظت اختيارها ← تظهر لحد ما حد يخبّيها بنفسه
    MONEY_START = 0                                  # أول عمود فلوس — المرساة بتتدوّر قبله

    # ---- التحميل والحفظ ------------------------------------------------------------
    def _init_columns(self, prefs: UserPrefsService | None, db: Any = None) -> None:
        self.prefs = prefs or UserPrefsService(db)
        self.visible_keys = self._load_columns()
        self.column_actions: dict[str, QAction] = {}
        self._anchor = self._first_shown(set(self.visible_keys))

    @property
    def pref_key(self) -> str:
        return f"{self.TARGET}.columns"

    def column_keys(self) -> list[str]:
        return [k for k, _t in self.COLUMNS]

    def default_columns(self) -> list[str]:
        keys = self.column_keys()
        if self.DEFAULT_COLUMNS is None:
            return keys
        return [k for k in keys if k in self.DEFAULT_COLUMNS or k in self.LOCKED_COLUMNS]

    def _load_columns(self) -> list[str]:
        saved = self.prefs.get_safe(self.pref_key)
        keys = self.column_keys()
        if isinstance(saved, list) and any(k in keys for k in saved):
            new = [k for k in self.NEW_COLUMNS if f"-{k}" not in saved]
            return [k for k in keys if k in saved or k in self.LOCKED_COLUMNS or k in new]
        return self.default_columns()

    def _save_columns(self) -> None:
        hidden = [f"-{k}" for k in self.NEW_COLUMNS if k not in self.visible_keys]
        self.prefs.set_safe(self.pref_key, [*self.visible_keys, *hidden])

    # ---- الزرار والقايمة --------------------------------------------------------------
    def column_note(self, key: str) -> str:
        """كلام زيادة جنب اسم العمود في القايمة (مثلاً «في الكل بس»)."""
        return "  (ثابت)" if key in self.LOCKED_COLUMNS else ""

    def make_columns_button(self) -> QPushButton:
        self.columns_button = self._button("⚙ الأعمدة", "refresh", lambda: None)  # type: ignore[attr-defined]
        self.columns_button.setToolTip("اختار الأعمدة اللي تظهر — اختيارك بيتحفظ لك")
        self.columns_button.setMenu(self._build_columns_menu())
        return self.columns_button

    def _build_columns_menu(self) -> QMenu:
        menu = QMenu(self)  # type: ignore[arg-type]
        menu.setLayoutDirection(Qt.RightToLeft)
        self.column_actions = {}
        for key, title in self.COLUMNS:
            action = QAction(title + self.column_note(key), menu)
            action.setCheckable(True)
            action.setChecked(key in self.visible_keys)
            action.setEnabled(key not in self.LOCKED_COLUMNS)
            action.toggled.connect(lambda on, k=key: self.set_column_visible(k, on))
            menu.addAction(action)
            self.column_actions[key] = action
        menu.addSeparator()
        reset = QAction("↺ الأعمدة الافتراضية", menu)
        reset.triggered.connect(self.reset_columns)
        menu.addAction(reset)
        return menu

    def set_column_visible(self, key: str, on: bool) -> None:
        if key in self.LOCKED_COLUMNS or key not in self.column_keys():
            return
        current = set(self.visible_keys)
        current.add(key) if on else current.discard(key)
        self.visible_keys = [k for k in self.column_keys() if k in current]
        self._save_columns()
        self._sync_column_actions()
        self.refresh_list()  # type: ignore[attr-defined]

    def reset_columns(self) -> None:
        self.visible_keys = self.default_columns()
        self._save_columns()
        self._sync_column_actions()
        self.refresh_list()  # type: ignore[attr-defined]

    def _sync_column_actions(self) -> None:
        for key, action in self.column_actions.items():
            action.blockSignals(True)
            action.setChecked(key in self.visible_keys)
            action.blockSignals(False)

    # ---- الجدول ----------------------------------------------------------------------
    def auto_hidden_columns(self) -> set[str]:
        """أعمدة الشاشة بتخبيها لوحدها دلوقتي (فوق اختيار المستخدم)."""
        return set()

    def shown_keys(self) -> list[str]:
        hidden = self.auto_hidden_columns()
        return [k for k in self.visible_keys if k not in hidden]

    def shown_columns(self) -> list[Column]:
        """الأعمدة اللي ظاهرة دلوقتي بالترتيب — للإكسل."""
        shown = set(self.shown_keys())
        return [c for c in self.COLUMNS if c[0] in shown]

    def _first_shown(self, shown: set[str]) -> str:
        return next((k for k, _t in self.COLUMNS[:self.MONEY_START] if k in shown), self.LOCKED_COLUMNS[0])

    def _apply_columns(self) -> None:
        shown = set(self.shown_keys())
        for c, (key, _t) in enumerate(self.COLUMNS):
            self.table.setColumnHidden(c, key not in shown)  # type: ignore[attr-defined]
        self._anchor = self._first_shown(shown)

    def anchor_col(self) -> int:
        return self.column_keys().index(self._anchor)

    def label_span(self) -> int:
        """كلام صفوف الرصيد والإجمالي ممدود من المرساة لحد أول عمود فلوس."""
        return self.MONEY_START - self.anchor_col()
