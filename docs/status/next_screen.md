# خريطة الشغل الجاي: المرحلة 9 «التقارير» (سعر التكلفة المختار)

> **اقرا الملف ده بس، وابدأ** (آخر حالة في أول [CLAUDE.md](../../CLAUDE.md)). أي دالة تحتاجها: `sed -n` على سطورها لوحدها. كل تقرير يخلص: الملف ده يتحدّث ويفضل أقل من 6 كيلوبايت.
> المرحلة 9 **بموافقة المستخدم** قبل البداية، وتقرير واحد في المرة، وأي شكل جديد بـ 5 نماذج الأول.

## المطلوب (القسم «المرحلة 9» في [الخطة](../superpowers/plans/2026-12-24-chosen-cost-layers.md))
1. **قيمة المخزن = مجموع طبقاته** (`inv.stock_layers`: صنف · مخزن · نوع · سعر · كمية)، مش الكمية × متوسط الشركة. الاختبار الواقع المتوقّع هنا: `tests/test_stock_valuation.py::test_average_by_kind_rounding_and_negative_stock`.
2. تقييم المخزون يعرض سطور التكاليف تحت الصنف · كشف «التكاليف اللي رصيدها بالسالب» (بتتقفل من شاشة الجرد والصنف مطابق).
3. أسئلة للمستخدم: «فروق التكلفة» تفضل ولا لأ · عمود «نوع البضاعة» في تقرير المبيعات.
4. اختبار `test_warehouse_values_add_up_to_company_value`: مجموع المخازن = قيمة الشركة = حساب المخزون 1105.
5. نص «بالمتوسط» يتشال من الشاشات والطباعة.

## الملفات (صغيرة، تتقرا كاملة)
| الملف | السطور |
|---|---|
| `app/repositories/stock_valuation_repository.py` · `app/ui/screens/stock_valuation_screen.py` | 67 · 197 |
| `app/repositories/warehouse_balances_repository.py` · `app/ui/screens/warehouse_balances_screen.py` | 46 · 336 |
| `app/repositories/stagnant_items_repository.py` | 97 |

نص «المتوسط» في الشاشات: `control_reconciliation_screen.py` 34 · `items_screen.py` 247 · `kpi_screen_base.py` 84 · `purchase_invoices_screen.py` 737 · `stock_valuation_screen.py` 64 و70 · `warehouse_balances_screen.py` 19 و56 و266 و286. وفي الخدمات: `item_service.py` 126 · `control_reconciliation_service.py` 133 · وراجع `year_closing_service.py` و`kpi_dashboard_service.py`.

## الجاهز
- الأسعار: `StockLedgerService.layers_many` (بتاريخ = أقل رصيد من اليوم ده لقدّام) · `balances_many` (دلوقتي، ومنه السالب) · `StockCountRepository.book_layers(مخزن، يوم)` = رصيد كل سعر آخر اليوم لكل أصناف المخزن باستعلام واحد.
- الصلاحية: `CostAccess.can_see_cost_price` · `cost_text` (`cost_panel.py`) لعرض السعر.
- القياس: `perf_tests/check_stock_reports.py`، والطبقات الوهمية من `fake_layers.py` جوه ROLLBACK. قاعدة القياس واقفة عند `0074`، والأصناف اللي `fake_layers` ماجهّزهاش من غير سعر (زي ما `check_count_screen.py` بيعالجها).

## مشاكل طلعت في الشاشات قبل كده (اختبار لكل واحدة لو تنطبق)
السيرفر واقع وقت التحميل والبيانات القديمة تحت عنوان جديد · الصلاحية اتسحبت والشاشة مفتوحة · السعر أو الدفتري في رسالة أو تلميح أو إكسل · رسالة بتظهر وتختفي بتكشف الرقم المخفي · «-5» بتبان «5-» في الجملة العربي (`_NumberDelegate` في الجدول و`\u200e` في النص) · استعلام لكل سطر · نص مقصوص على 1366×700. والاختبار اللي ممكن يفتح نافذة لازم يسكّتها، وإلا بيقف للأبد.
