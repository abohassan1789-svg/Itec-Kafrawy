"""إعدادات طباعة تقرير المشتريات والمرتجعات."""
from functools import partial

from app.printing.trade_report import TradeLayout, trade_pdf
from app.services.purchase_report_service import MONEY

purchases_pdf = partial(trade_pdf, layout=TradeLayout("purchase", "supplier", "كل الموردين", "شراء", "مشتريات", MONEY))
