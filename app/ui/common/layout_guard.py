"""حماية من قفلة البرنامج ``0xc0000374`` (تحرير الذاكرة مرتين) وقت ما الـ GC يلمّ شاشة.

**السبب (PySide6 6.11):** ``outer.addLayout(inner)`` و``inner`` فيه عناصر بيعمل wrapper في بايثون لكل
``QWidgetItem``/``QSpacerItem`` جواه، ويسجّله كإن ``outer`` أبوه. لما الـ GC يلمّ الشاشة ويوصل للـ wrapper ده **قبلها**
بيرجّع ملكيته لبايثون ويمسح الـ item — والـ item مش ``QObject`` فالـ layout مابيعرفش، ولما الشاشة تتمسح بيمسحه تاني.
الترتيب بيتغيّر حسب اللي اتحمّل قبل كده، فالقفلة بتظهر وتختفي. (``addRow`` و``setLayout`` مابيعملوش الـ wrappers دي.)

**الحل:** بعد الإضافة على طول الـ wrappers دي بتتبطّل (``invalidate``): الـ item نفسه زي ما هو ومالكه Qt لوحده.
بيتركّب مرة واحدة من ``app/ui/__init__.py`` ← كل الشاشات، الموجودة والجديدة، من غير ما تتعدل.
"""

from __future__ import annotations

from functools import wraps

from PySide6.QtWidgets import QBoxLayout, QGridLayout, QLayout
from shiboken6 import invalidate

_METHODS = ((QBoxLayout, "addLayout"), (QBoxLayout, "insertLayout"), (QGridLayout, "addLayout"))
_installed = False


def _release_items(layout: QLayout) -> None:
    for i in range(layout.count()):
        item = layout.itemAt(i)
        child = item.layout()
        if child is not None:
            _release_items(child)            # الـ layout نفسه QObject ← مسحه آمن ومابيتبطّلش
        else:
            invalidate(item)


def _guarded(original):
    @wraps(original)
    def method(self, *args, **kwargs):
        result = original(self, *args, **kwargs)
        if self.parentWidget() is not None:  # layout لسه مالوش شاشة: الـ wrappers بتتعمل لما يتضاف هو نفسه
            for value in (*args, *kwargs.values()):
                if isinstance(value, QLayout):
                    _release_items(value)
        return result

    return method


def install() -> None:
    """مرة واحدة على البرنامج."""
    global _installed
    if _installed:
        return
    _installed = True
    for cls, name in _METHODS:
        setattr(cls, name, _guarded(getattr(cls, name)))
