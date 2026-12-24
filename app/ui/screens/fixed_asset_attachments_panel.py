"""تبويب «📎 المرفقات» في «سجل الأصول الثابتة» — النموذج 7 «متجمّعة حسب التصنيف» (اختيار المستخدم 2026-12-06).

```
┌ [➕ إضافة مرفق][👁 فتح][💾 حفظ نسخة][✏️ البيانات][🗑 مسح]         pdf · صور · Word · Excel · txt — لحد 20 ميجا ┐
│ ▾ فاتورة الشراء                                                          1 مرفق · 402 KB │
│   PDF │ فاتورة الشراء │ فاتورة_هايلكس.pdf │ 402 KB │ user — 06/12/2026 10:14                  │
│ ▾ رخصة / ترخيص                                                           1 مرفق · 1.76 MB │
│   JPG │ رخصة السيارة 2026 │ …                                                             │
│ 4 مرفق · الإجمالي 5.30 MB                                                                 │
└──────────────────────────────────────────────────────────────────────────────┘
```
* الملف جوه القاعدة (زي Hr GAD): «👁 فتح» (أو دبل كليك) = نسخة مؤقتة بتتفتح بالبرنامج بتاعها · «💾 حفظ نسخة» =
  في المكان اللي تختاره · «➕» = تختار ملف (أو أكتر) ← نافذة صغيرة: العنوان والتصنيف والملاحظات · أو اسحب الملف
  على التبويب.
* الصلاحيات من صلاحيات الشاشة: «عرض» فتح ونسخة · «تعديل» إضافة وتعديل البيانات · «حذف» مسح — حتى لو الأصل مرحّل.
* الأصل الجديد: المرفقات بعد أول «حفظ مسودة» (لازم يبقى له كود).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.security.session import SESSION
from app.services.errors import ConcurrentEditError
from app.services.fixed_asset_attachment_service import (
    CATEGORIES,
    FILE_FILTER,
    FixedAssetAttachmentService,
    format_size,
    suggest_category,
)
from app.ui.common import messages
from app.ui.common.theme import toolbar_button_style
from app.ui.screens.journal_entries_screen import ltr
from app.ui.screens.vouchers_screen import GREEN_BUTTON, MUTED, WHITE_BUTTON

TITLE = "المرفقات"
TAB_TEXT = "📎 المرفقات"
HEADERS = ["النوع", "العنوان", "اسم الملف", "الحجم", "رفعه — إمتى"]
(C_KIND, C_TITLE, C_FILE, C_SIZE, C_BY) = range(5)
KIND_COLORS = {"pdf": "#DC2626", "jpg": "#F59E0B", "jpeg": "#F59E0B", "png": "#F59E0B", "doc": "#2563EB",
               "docx": "#2563EB", "xls": "#16A34A", "xlsx": "#16A34A", "txt": "#64748B"}
HINT = "pdf · صور · Word · Excel · txt — لحد 20 ميجا · أو اسحب الملف هنا"
TREE_STYLE = ("QTreeWidget { background:#FFFFFF; border:1px solid #E2E8F0; border-radius:6px; }"
              "QTreeWidget::item { padding:4px 2px; }"
              "QTreeWidget::item:selected { background:#E7F6EE; color:#0B3B23; }"
              "QHeaderView::section { background:#137A38; color:#FFFFFF; font-weight:800; padding:6px; border:none; }")
ID_ROLE = Qt.UserRole


def open_path(path: Path) -> bool:
    """يفتح الملف بالبرنامج بتاعه (Acrobat / Word / Excel / عارض الصور) — الاختبارات بتبدّلها."""
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


class AttachmentDetailsDialog(QDialog):
    """بيانات المرفق: العنوان * · التصنيف · الملاحظات (+ اسم الملف وحجمه للعرض)."""

    def __init__(self, file_name: str, size: int, title: str, category: str, notes: str = "",
                 parent: QWidget | None = None, editing: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("بيانات المرفق" if editing else "إضافة مرفق")
        self.setLayoutDirection(Qt.RightToLeft)
        self.setMinimumWidth(520)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)
        form = QFormLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(10)
        file_label = QLabel(f"{ltr(file_name)} — {ltr(format_size(size))}")
        file_label.setStyleSheet(f"color:{MUTED}; font-weight:800;")
        self.title_edit = QLineEdit(title)
        self.title_edit.setMaxLength(150)
        self.title_edit.setMinimumHeight(32)
        self.category_combo = QComboBox()
        self.category_combo.setMinimumHeight(32)
        for code, name in CATEGORIES.items():
            self.category_combo.addItem(name, code)
        self.category_combo.setCurrentIndex(max(0, self.category_combo.findData(category)))
        self.notes_edit = QPlainTextEdit(notes or "")
        self.notes_edit.setFixedHeight(64)
        self.notes_edit.setPlaceholderText("اختياري")
        form.addRow("الملف", file_label)
        form.addRow("العنوان *", self.title_edit)
        form.addRow("التصنيف", self.category_combo)
        form.addRow("ملاحظات", self.notes_edit)
        root.addLayout(form)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        ok = QPushButton("💾 حفظ" if editing else "➕ إضافة")
        ok.setStyleSheet(GREEN_BUTTON)
        ok.setMinimumHeight(34)
        ok.clicked.connect(self._accept)
        cancel = QPushButton("إلغاء")
        cancel.setStyleSheet(WHITE_BUTTON)
        cancel.setMinimumHeight(34)
        cancel.clicked.connect(self.reject)
        buttons.addWidget(ok)
        buttons.addWidget(cancel)
        root.addLayout(buttons)
        self.title_edit.setFocus()
        self.title_edit.selectAll()

    def _accept(self) -> None:
        if not self.title_edit.text().strip():
            messages.warn(self, "بيانات المرفق", "اكتب العنوان.")
            return
        self.accept()

    def values(self) -> dict[str, Any]:
        return {"title": self.title_edit.text(), "category": self.category_combo.currentData(),
                "notes": self.notes_edit.toPlainText()}

    @classmethod
    def ask(cls, parent: QWidget | None, file_name: str, size: int, title: str, category: str,
            notes: str = "", editing: bool = False) -> dict[str, Any] | None:
        """النافذة ← البيانات أو ``None`` لو اتلغت (الاختبارات بتبدّلها)."""
        dialog = cls(file_name, size, title, category, notes, parent, editing)
        return dialog.values() if dialog.exec() else None


class AssetAttachmentsPanel(QWidget):
    """التبويب نفسه — ``set_asset(record)`` مع كل تحميل للأصل في الشاشة."""

    count_changed = Signal(int)

    def __init__(self, service: FixedAssetAttachmentService | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.service = service or FixedAssetAttachmentService()
        self.asset: dict[str, Any] | None = None
        self.rows: list[dict[str, Any]] = []
        self.setAcceptDrops(True)
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 8, 8, 6)
        col.setSpacing(6)
        bar = QHBoxLayout()
        bar.setSpacing(6)
        self.add_button = self._button("➕ إضافة مرفق", "new", self.add_files,
                                       "تختار ملف أو أكتر ← العنوان والتصنيف — الملف بيتخزّن جوه القاعدة")
        self.open_button = self._button("👁 فتح", "save", self.open_selected,
                                        "بيفتح المرفق بالبرنامج بتاعه (أو دبل كليك على الصف)")
        self.copy_button = self._button("💾 حفظ نسخة", "export", self.save_copy, "نسخة من الملف في المكان اللي تختاره")
        self.meta_button = self._button("✏️ البيانات", "edit", self.edit_meta, "العنوان والتصنيف والملاحظات")
        self.delete_button = self._button("🗑 مسح", "delete", self.delete_selected, "مسح المرفق نهائي من القاعدة")
        for b in (self.add_button, self.open_button, self.copy_button, self.meta_button, self.delete_button):
            bar.addWidget(b)
        bar.addStretch(1)
        self.hint_label = QLabel(HINT)
        self.hint_label.setStyleSheet(f"color:{MUTED}; font-weight:700;")
        bar.addWidget(self.hint_label)
        col.addLayout(bar)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(len(HEADERS))
        self.tree.setHeaderLabels(HEADERS)
        self.tree.setStyleSheet(TREE_STYLE)
        self.tree.setIndentation(14)
        self.tree.setRootIsDecorated(True)
        self.tree.setSelectionMode(QAbstractItemView.SingleSelection)
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        header = self.tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(C_KIND, QHeaderView.Fixed)
        self.tree.setColumnWidth(C_KIND, 70)
        header.setSectionResizeMode(C_TITLE, QHeaderView.Stretch)
        header.setSectionResizeMode(C_FILE, QHeaderView.Stretch)
        header.setSectionResizeMode(C_SIZE, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(C_BY, QHeaderView.ResizeToContents)
        self.tree.itemSelectionChanged.connect(self._sync_buttons)
        self.tree.itemDoubleClicked.connect(self._on_double)
        self.tree.setMinimumHeight(140)
        col.addWidget(self.tree, 1)
        self.empty_label = QLabel("")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setStyleSheet("color:#94A3B8; font-weight:800; padding:24px;")
        col.addWidget(self.empty_label, 1)
        self.footer = QLabel("")
        self.footer.setStyleSheet("color:#0B3B23; background:#EAF6EF; border:1px solid #D7EBDF; border-radius:6px; "
                                  "padding:5px 10px; font-weight:800;")
        col.addWidget(self.footer)
        self.set_asset(None)

    def _button(self, text: str, kind: str, slot, tip: str) -> QPushButton:
        button = QPushButton(text)
        button.setFixedHeight(32)
        button.setCursor(Qt.PointingHandCursor)
        button.setStyleSheet(toolbar_button_style(kind))
        button.setMinimumWidth(button.fontMetrics().horizontalAdvance(text) + 26)
        button.setToolTip(tip)
        button.clicked.connect(slot)
        return button

    # ---- الحالة -----------------------------------------------------------------
    @property
    def asset_id(self) -> int | None:
        return int(self.asset["id"]) if self.asset and self.asset.get("id") else None

    def set_asset(self, record: dict[str, Any] | None) -> None:
        """الأصل المفتوح في الشاشة (``None`` = جديد لسه مااتحفظش / فاضي)."""
        self.asset = record
        self.reload()

    def reload(self, select_id: int | None = None) -> None:
        current = select_id or self.selected_id()
        self.rows = []
        if self.asset_id is not None and self.service.can_view():
            try:
                self.rows = self.service.list_for_asset(self.asset_id)
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, TITLE, exc)
        self._fill(current)
        self.count_changed.emit(len(self.rows))

    def _fill(self, select_id: int | None) -> None:
        self.tree.clear()
        bold = QFont(self.tree.font())
        bold.setBold(True)
        target = None
        for code, name in CATEGORIES.items():
            group = [r for r in self.rows if r["category"] == code]
            if not group:
                continue
            size = sum(int(r["file_size"]) for r in group)
            head = QTreeWidgetItem([f"{name}   —   {len(group)} مرفق · {ltr(format_size(size))}"])
            head.setFirstColumnSpanned(True)
            head.setFont(0, bold)
            head.setForeground(0, QBrush(QColor("#334155")))
            head.setBackground(0, QBrush(QColor("#F1F5F9")))
            head.setFlags(Qt.ItemIsEnabled)
            self.tree.addTopLevelItem(head)
            head.setFirstColumnSpanned(True)
            for r in group:
                when = r["created_at"].astimezone().strftime("%d/%m/%Y %H:%M") if r.get("created_at") else ""
                item = QTreeWidgetItem(["", r["title"], ltr(r["file_name"]), ltr(format_size(r["file_size"])),
                                        f"{ltr(r.get('created_by_name') or '')} — {ltr(when)}"])
                item.setData(0, ID_ROLE, int(r["id"]))
                item.setText(C_KIND, r["file_ext"].upper())
                item.setTextAlignment(C_KIND, Qt.AlignCenter)
                item.setForeground(C_KIND, QBrush(QColor(KIND_COLORS.get(r["file_ext"], MUTED))))
                item.setFont(C_KIND, bold)
                tip = r["notes"] or ""
                for c in range(len(HEADERS)):
                    item.setToolTip(c, tip)
                head.addChild(item)
                if select_id is not None and int(r["id"]) == int(select_id):
                    target = item
            head.setExpanded(True)
        if target is None and self.rows:
            first = self.tree.topLevelItem(0)
            target = first.child(0) if first is not None else None
        if target is not None:
            self.tree.setCurrentItem(target)
        has = bool(self.rows)
        self.tree.setVisible(has)
        self.empty_label.setVisible(not has)
        if self.asset_id is None:
            self.empty_label.setText("احفظ الأصل الأول («حفظ مسودة») وبعدين ضيف المرفقات — المرفقات بتتربط بكود الأصل.")
        else:
            self.empty_label.setText("مفيش مرفقات للأصل ده — دوس «➕ إضافة مرفق» أو اسحب الملف هنا.")
        total = sum(int(r["file_size"]) for r in self.rows)
        self.footer.setText(f"{len(self.rows)} مرفق · الإجمالي {ltr(format_size(total))}" if has else "")
        self.footer.setVisible(has)
        self._sync_buttons()

    def selected_id(self) -> int | None:
        item = self.tree.currentItem() if hasattr(self, "tree") else None
        value = item.data(0, ID_ROLE) if item is not None else None
        return int(value) if value is not None else None

    def selected(self) -> dict[str, Any] | None:
        sid = self.selected_id()
        return next((r for r in self.rows if int(r["id"]) == sid), None) if sid is not None else None

    def _sync_buttons(self) -> None:
        has_asset, picked = self.asset_id is not None, self.selected() is not None
        self.add_button.setEnabled(has_asset and self.service.can_add())
        self.open_button.setEnabled(picked and self.service.can_view())
        self.copy_button.setEnabled(picked and self.service.can_view())
        self.meta_button.setEnabled(picked and self.service.can_add())
        self.delete_button.setEnabled(picked and self.service.can_delete())
        self.add_button.setVisible(self.service.can_add())
        self.meta_button.setVisible(self.service.can_add())
        self.delete_button.setVisible(self.service.can_delete())
        self.hint_label.setText(HINT if has_asset else "احفظ الأصل الأول عشان تضيف مرفقات")

    # ---- الإجراءات -----------------------------------------------------------------
    def add_files(self, paths: list[str] | None = None) -> int:
        """➕: تختار ملف أو أكتر (أو جايين من السحب) ← البيانات ← إضافة. بيرجّع عدد اللي اتضاف."""
        if self.asset_id is None or not self.service.can_add():
            if self.asset_id is None:
                messages.warn(self, TITLE, "احفظ الأصل الأول («حفظ مسودة») — المرفقات بتتربط بكود الأصل.")
            return 0
        if not paths:
            paths, _ = QFileDialog.getOpenFileNames(self, "اختار المرفقات", "", FILE_FILTER)
        added, last = 0, None
        for path in paths or []:
            try:
                info = self.service.read_file(path)
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, f"تعذّر إضافة «{Path(path).name}»", exc)
                continue
            values = AttachmentDetailsDialog.ask(self, info["file_name"], info["file_size"],
                                                 Path(info["file_name"]).stem, suggest_category(info["file_ext"]))
            if values is None:
                continue
            try:
                last = self.service.add(self.asset_id, info, values["title"], values["category"], values["notes"])
            except Exception as exc:  # noqa: BLE001
                messages.show_error(self, f"تعذّر إضافة «{info['file_name']}»", exc)
                continue
            added += 1
        if added:
            self.reload(last)
        return added

    def _on_double(self, item: QTreeWidgetItem, _column: int) -> None:
        if item.data(0, ID_ROLE) is not None:
            self.open_selected()

    def open_selected(self) -> None:
        row = self.selected()
        if row is None or not self.service.can_view():
            return
        try:
            path = self.service.temp_copy(int(row["id"]))
        except Exception as exc:  # noqa: BLE001
            self._failed("تعذّر فتح المرفق", exc)
            return
        if not open_path(path):
            messages.warn(self, TITLE, f"مفيش برنامج على الجهاز ده بيفتح ملفات {ltr(row['file_ext'].upper())} — "
                                       "استخدم «💾 حفظ نسخة».")

    def save_copy(self) -> None:
        row = self.selected()
        if row is None or not self.service.can_view():
            return
        owner = SESSION.identity
        target, _ = QFileDialog.getSaveFileName(self, "حفظ نسخة من المرفق", row["file_name"],
                                                f"{row['file_ext'].upper()} (*.{row['file_ext']})")
        if not target or owner != SESSION.identity:
            return
        try:
            self.service.save_copy(int(row["id"]), target)
        except Exception as exc:  # noqa: BLE001
            self._failed("تعذّر حفظ النسخة", exc)
            return
        messages.info(self, TITLE, f"اتحفظت نسخة من «{row['title']}».")

    def edit_meta(self) -> None:
        row = self.selected()
        if row is None or not self.service.can_add():
            return
        values = AttachmentDetailsDialog.ask(self, row["file_name"], row["file_size"], row["title"], row["category"],
                                             row["notes"] or "", editing=True)
        if values is None:
            return
        try:
            self.service.update_meta(int(row["id"]), values["title"], values["category"], values["notes"],
                                     expected_version=row["row_version"])
        except Exception as exc:  # noqa: BLE001
            self._failed("تعذّر حفظ بيانات المرفق", exc)
            return
        self.reload(int(row["id"]))

    def delete_selected(self) -> None:
        row = self.selected()
        if row is None or not self.service.can_delete():
            return
        if not messages.ask_yes_no(self, "مسح مرفق", f"تمسح المرفق «{row['title']}» ({row['file_name']})؟\n"
                                                    "المسح نهائي من القاعدة."):
            return
        try:
            self.service.delete(int(row["id"]), expected_version=row["row_version"])
        except Exception as exc:  # noqa: BLE001
            self._failed("تعذّر مسح المرفق", exc)
            return
        self.reload()

    def _failed(self, title: str, exc: BaseException) -> None:
        """الغلط + لو المرفق اتغيّر / اتمسح من جهاز تاني ← القايمة بتتحدّث لوحدها."""
        refresh = isinstance(exc, ConcurrentEditError) or "جهاز تاني" in str(exc)
        if refresh:
            self.reload()
            messages.warn(self, title, f"{messages.error_text(exc)}\n\n{messages.REFRESHED_NOTE}")
            return
        messages.show_error(self, title, exc)

    # ---- السحب والإفلات ------------------------------------------------------------
    def dragEnterEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        if event.mimeData().hasUrls() and self.asset_id is not None and self.service.can_add():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: ANN001, N802 - Qt
        paths = [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            event.acceptProposedAction()
            self.add_files(paths)
