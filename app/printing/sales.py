"""إعدادات طباعة تقرير المبيعات والمرتجعات."""
from functools import partial

from app.printing.trade_report import TradeLayout, trade_pdf
from app.services.sales_report_service import MONEY

sales_pdf = partial(trade_pdf, layout=TradeLayout("sale", "customer", "كل العملاء", "بيع", "مبيعات", MONEY))
